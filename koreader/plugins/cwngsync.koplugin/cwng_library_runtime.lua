--[[
Runtime half of the CWNG library folder. library.lua decides what the folder
must hold; this file talks to the server and the disk, and is mixed into the
CWNGSync plugin class by main.lua.

Two paths matter to the reader:
  * syncLibrary   - fetches the manifest and brings the folder in line with it,
                    one file per UI tick so the device stays responsive.
  * the open hook - tapping a placeholder downloads the real book over it and
                    opens that instead, from anywhere KOReader opens a book.
]]

local Annotations = require("koreader_annotations_provider")
local BookList = require("ui/widget/booklist")
local BookUpdate = require("cwng_book_update")
local DataStorage = require("datastorage")
local Device = require("device")
local DocSettings = require("docsettings")
local InfoMessage = require("ui/widget/infomessage")
local Json = require("json")
local BookIndex = require("cwng_book_index")
local Descriptions = require("cwng_descriptions")
local Library = require("cwng_library")
local Setup = require("cwng_setup")
local ZipEntry = require("cwng_zip_entry")
local LuaSettings = require("luasettings")
local NetworkMgr = require("ui/network/manager")
local Reach = require("server_reach")
local Notification = require("ui/widget/notification")
local UIManager = require("ui/uimanager")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local ffiUtil = require("ffi/util")
local util = require("util")
local T = ffiUtil.template
local _ = require("cwng_l10n")
-- Looked up when used: the plain gettext some suites load in its place has none.
local function N_(msgid, plural, n) return _.ngettext(msgid, plural, n) end

local Runtime = {}

local PLACEHOLDER_MAX_BYTES = 1024 * 1024
-- Automatic syncs (network up, wake, file browser shown) are at most this
-- often. A manual "Sync now" and the first sync after setup ignore it.
local LIBRARY_SYNC_INTERVAL = 5 * 60
-- Only a guard against a server that never stops paging: a list cut short is
-- never applied, since every book past the cut would look as if it had left the
-- library. 5000 pages is a quarter of a million books at LIBRARY_PAGE_SIZE.
local MAX_MANIFEST_PAGES = 5000
-- Books per manifest page. The server reads every listed file to give its
-- checksum, so on a cold disk a page of its default 200 took tens of seconds,
-- all of it with KOReader unable to read a tap (#2329). A small page keeps
-- each blocking request short; the pages in between let input through.
local LIBRARY_PAGE_SIZE = 50
local PLACEHOLDER_TIMEOUTS = { 5, 20 }
-- The book itself has arrived: its description is not worth a long wait.
local DESCRIPTION_TIMEOUTS = { 2, 4 }
-- Steps that download from the server, and how many may fail in a row before
-- the sync stops rather than waiting out every remaining book's timeouts.
local DOWNLOADING_OPS = { create_placeholder = true, refresh_placeholder = true, update_download = true }
-- An automatic sync brings at most this many downloaded books up to date, none
-- bigger than this, and only while no book is open: each is a whole book, and
-- its download holds the screen. The rest wait for the next one or Sync now.
local AUTOMATIC_UPDATES = 3
local AUTOMATIC_UPDATE_MAX_BYTES = 10 * 1024 * 1024
local AUTOMATIC_UPDATE_TIMEOUTS = { 5, 20 }
local STOP_AFTER_FAILED_DOWNLOADS = 3
-- Without Turbo a request holds KOReader's screen until it ends, and on a
-- weak network a list page took the whole 30 seconds it was allowed, long
-- enough for Android to report KOReader as not responding (#2329). Nobody is
-- waiting on an automatic sync (wake, network up, file browser shown), so
-- each of its requests gets these limits instead, and it stops at the first
-- request that runs out: the next automatic sync, an interval later, tries
-- again. Sync now and the first sync after setup keep the long limits.
local AUTOMATIC_TIMEOUTS = { 3, 6 }
local AUTOMATIC_STOP_AFTER_FAILED_DOWNLOADS = 1
local function isAutomatic(opts)
    return not (opts.interactive or opts.after_setup)
end
-- Sync now and the first fill after setup have somebody waiting for them; an
-- automatic sync stays quiet unless the reader wants to see it (#2708).
local function showsProgress(self, opts)
    return not isAutomatic(opts)
        or (opts.interactive ~= false and self.settings.show_library_sync == true)
end
-- A proxy answers these for a server that is down or out of reach.
local GATEWAY_ERRORS = { [502] = true, [503] = true, [504] = true }
-- The records are saved after this many steps that changed a file, so a
-- KOReader closed mid-sync fetches at most these again on the next start.
local SAVE_EVERY_STEPS = 10
-- KOReader runs every task that is due before it reads a tap, and a nextTick
-- task is due at once: a chain of them holds the screen until it ends (#2329).
-- Sync requests block unless Turbo is on, so a step that downloaded, and every
-- few quick steps, hands the next one to the loop this much later instead.
local STEP_PAUSE_SECONDS = 0.2
local QUICK_STEPS_PER_PAUSE = 20
-- The progress notice is renewed this often during a first fill (books added),
-- and only for a fill at least this big: a few books need no notice.
local PROGRESS_EVERY_STEPS = 18
local PROGRESS_MIN_BOOKS = 5
-- And this often while books move to another folder.
local MOVES_PER_NOTICE = 10

-- Shared by the file browser's and the reader's plugin instances: there is one
-- library and one sync at a time, whichever instance started it.
local shared = {
    running = nil,
    last_sync = nil,
    state = nil,
    store = nil,
    plugin = nil,
}
Runtime._shared = shared

-- One notice at a time: a toast, so a tap still reaches the screen under it.
-- Renewed rather than stacked while a long first fill runs (#2329).
local function showProgress(text)
    if shared.progress then UIManager:close(shared.progress) end
    shared.progress = Notification:new{ text = text, timeout = 4 }
    UIManager:show(shared.progress)
end

local function store()
    if not shared.store then
        shared.store = LuaSettings:open(DataStorage:getSettingsDir() .. "/cwngsync_library.lua")
    end
    return shared.store
end

-- The server's list of books is most of the state's size (thousands of
-- entries) and changes once per sync, while the per-book records change with
-- every step and every book opened. So it lives in a file of its own, written
-- only when a sync brings a new list.
local function manifestStore()
    if not shared.manifest_store then
        shared.manifest_store = LuaSettings:open(DataStorage:getSettingsDir() .. "/cwngsync_library_list.lua")
    end
    return shared.manifest_store
end

-- The per-book records change a few at a time (a step of a sync, a book
-- opened or sent), but each save used to serialise and rewrite all of them,
-- on KOReader's main thread: half a megabyte for a few thousand books, long
-- enough for Android to report KOReader as not responding (#2329). So they
-- live in files of RECORDS_PER_FILE consecutive book ids each, in a folder
-- of their own, and a save rewrites only the files holding a record that
-- changed. cwngsync_library.lua keeps the rest of the state and names those
-- files; an earlier version kept the records in it, and they move out on the
-- first save.
local RECORDS_PER_FILE = 64
local RECORDS_LAYOUT = 1

local function recordsFolder()
    return DataStorage:getSettingsDir() .. "/cwngsync_library"
end

local function partOf(id)
    local n = tonumber(id)
    if n and n >= 0 and n == math.floor(n) then
        return string.format("%d", math.floor(n / RECORDS_PER_FILE))
    end
    return "other"
end

local function partStore(part)
    shared.part_stores = shared.part_stores or {}
    local file = shared.part_stores[part]
    if not file then
        file = LuaSettings:open(recordsFolder() .. "/books_" .. part .. ".lua")
        shared.part_stores[part] = file
    end
    return file
end

local function copyValue(value)
    if type(value) ~= "table" then return value end
    local out = {}
    for k, v in pairs(value) do out[k] = copyValue(v) end
    return out
end

local function sameValue(a, b)
    if a == b then return true end
    if type(a) ~= "table" or type(b) ~= "table" then return false end
    for k, v in pairs(a) do
        if not sameValue(v, b[k]) then return false end
    end
    for k in pairs(b) do
        if a[k] == nil then return false end
    end
    return true
end

function Runtime:getLibraryState()
    if not shared.state then
        local file = store()
        local raw = file:readSetting("state")
        -- What the record files hold, by book id: a save compares the records
        -- against it to find the files that need writing.
        shared.saved_books, shared.saved_parts = {}, {}
        if type(raw) == "table" and raw.books == nil
                and file:readSetting("records_layout") == RECORDS_LAYOUT then
            local books = {}
            for _, part in ipairs(file:readSetting("record_files") or {}) do
                local records = partStore(part):readSetting("books")
                if type(records) == "table" then
                    for id, record in pairs(records) do
                        books[id] = record
                        shared.saved_books[id] = copyValue(record)
                    end
                    shared.saved_parts[part] = true
                end
            end
            raw.books = books
        end
        local state = Library.loadState(raw)
        if state.manifest == nil then
            local list = manifestStore()
            if list:readSetting("revision") == state.revision then
                state.manifest = list:readSetting("manifest")
                state.shelves = list:readSetting("shelves")
                shared.saved_manifest = state.manifest
            end
        end
        shared.state = state
    end
    return shared.state
end

local function flush(file, what)
    local ok, err = pcall(file.flush, file)
    if not ok then logger.warn("CWNGSync: could not save library", what, err) end
    return ok
end

-- Writes the record files holding a record that changed since they were last
-- written, and returns the names of every file that holds records.
local function saveRecords(books)
    local saved = shared.saved_books
    local changed = {}
    for id, record in pairs(books) do
        if not sameValue(record, saved[id]) then changed[partOf(id)] = {} end
    end
    for id in pairs(saved) do
        if books[id] == nil then changed[partOf(id)] = {} end
    end
    if next(changed) then
        local folder = recordsFolder()
        if not util.directoryExists(folder) then util.makePath(folder) end
        for id, record in pairs(books) do
            local records = changed[partOf(id)]
            if records then records[id] = record end
        end
        for part, records in pairs(changed) do
            local file = partStore(part)
            file:saveSetting("books", records)
            -- A file that could not be written stays changed, so the next
            -- save tries it again.
            if flush(file, "records") then
                for id in pairs(saved) do
                    if partOf(id) == part and records[id] == nil then saved[id] = nil end
                end
                for id, record in pairs(records) do saved[id] = copyValue(record) end
                shared.saved_parts[part] = next(records) ~= nil or nil
            end
        end
    end
    local parts = {}
    for part in pairs(shared.saved_parts) do parts[#parts + 1] = part end
    table.sort(parts)
    return parts
end

function Runtime:saveLibraryState()
    local state = self:getLibraryState()
    local manifest, shelves, books = state.manifest, state.shelves, state.books
    if manifest ~= nil and manifest ~= shared.saved_manifest then
        local list = manifestStore()
        list:saveSetting("revision", state.revision)
        list:saveSetting("manifest", manifest)
        list:saveSetting("shelves", shelves)
        flush(list, "list")
        shared.saved_manifest = manifest
    end
    local parts = saveRecords(books)
    -- The rest of the state, without the list and the records, and only when
    -- it changed.
    state.manifest, state.shelves, state.books = nil, nil, nil
    local head = { state = state, record_files = parts }
    if not sameValue(head, shared.saved_head) then
        local file = store()
        file:saveSetting("state", state)
        file:saveSetting("records_layout", RECORDS_LAYOUT)
        file:saveSetting("record_files", parts)
        if flush(file, "state") then shared.saved_head = copyValue(head) end
    end
    state.manifest, state.shelves, state.books = manifest, shelves, books
end

function Runtime:isConfigured()
    local s = self.settings
    return type(s) == "table" and type(s.server) == "string" and s.server ~= ""
        and type(s.username) == "string" and s.username ~= ""
        and type(s.password) == "string" and s.password ~= ""
end

-- On for a device connected through setup (code, ready-made plugin or first
-- sign-in); an existing progress-sync install keeps its folders as they are
-- until the reader turns the library on.
function Runtime:libraryEnabled()
    return self:isConfigured() and self.settings.library_enabled == true
end

-- The folder is fixed the first time it is needed, so later changes to
-- KOReader's home folder (which setup points at this folder) cannot move it.
function Runtime:getLibraryRoot()
    local root = self.settings.library_root
    if type(root) == "string" and root ~= "" then return root end
    root = Library.defaultRoot({
        isKindle = Device:isKindle(),
        isKobo = Device:isKobo(),
        home_dir = G_reader_settings:readSetting("home_dir") or Device.home_dir,
    })
    self.settings.library_root = root
    return root
end

-- Where downloaded and sent books are kept: the library folder, or a folder the
-- reader chose for them (#2522), which then holds no covers.
function Runtime:getBooksFolder()
    local folder = self.settings.books_folder
    if type(folder) == "string" and folder ~= "" then return folder end
    return self:getLibraryRoot()
end

-- Whether that folder is out of reach now, its memory card taken out say.
function Runtime:booksFolderAway()
    local folder = self:getBooksFolder()
    return folder ~= self:getLibraryRoot() and not util.directoryExists(folder)
end

function Runtime.missingFolderText(folder)
    return T(_("the folder for downloaded books, %1, is not there. Put its memory card back, or choose another folder under CWNG library ▸ Folder for downloaded books"),
        folder)
end

local function asideText(aside)
    return T(_("Books from the account this device used before are now in the folder “%1”. Menu ▸ Browse files shows them."),
        aside:match("[^/]+$"))
end

-- Whose library and queued reading this device holds: one account on one server.
function Runtime:accountOwner()
    return Setup.accountKey(self.settings.server, self.settings.username)
end

function Runtime:newSyncClient()
    local CWNGSyncClient = require("CWNGSyncClient")
    return CWNGSyncClient:new{
        service_url = self.settings.server .. "/kosync",
        service_spec = self.path .. "/api.json",
    }
end

local MARKER = "META-INF/cwng-placeholder.json"

local function readMarker(path)
    local ok_require, Archiver = pcall(require, "ffi/archiver")
    if not ok_require then return ZipEntry.read(path, MARKER) end
    local arc = Archiver.Reader:new()
    if not arc:open(path) then return nil end
    -- The reader only knows an entry once it has walked past it, so a lookup
    -- by name before iterating finds nothing.
    local ok, content = pcall(function()
        for entry in arc:iterate() do
            if entry.path == MARKER then return arc:extractToMemory(entry.path) end
        end
    end)
    pcall(arc.close, arc)
    return ok and content or nil
end

-- The book id written inside a placeholder by the server, or nil for any
-- other file. Only small files are opened; a real book is never unzipped here.
function Runtime.readPlaceholderId(path)
    local attributes = lfs.attributes(path)
    if not attributes or attributes.mode ~= "file" or attributes.size > PLACEHOLDER_MAX_BYTES then
        return nil
    end
    local content = readMarker(path)
    if type(content) ~= "string" or content == "" then return nil end
    local ok_json, data = pcall(Json.decode, content)
    if ok_json and type(data) == "table" then return tonumber(data.book_id) end
    return nil
end

local function openDocumentPath()
    local ok, ReaderUI = pcall(require, "apps/reader/readerui")
    local instance = ok and ReaderUI.instance
    return instance and instance.document and instance.document.file or nil
end

-- Has KOReader read the series and authors of the library's books, so that lists
-- by series are whole (see cwng_book_index.lua).
function Runtime:indexLibraryBooks()
    if not self:libraryEnabled() then return end
    local paths = {}
    for _, known in pairs(self:getLibraryState().books or {}) do
        if known.path then paths[#paths + 1] = known.path end
    end
    BookIndex.start(paths, function() return self:libraryEnabled() and not openDocumentPath() end)
end

function Runtime:libraryProbe()
    return {
        attributes = function(path)
            local a = lfs.attributes(path)
            if not a or a.mode ~= "file" then return nil end
            return { size = a.size, modification = a.modification }
        end,
        digest = function(path) return self:getDocumentContentDigest(path) end,
        placeholderId = Runtime.readPlaceholderId,
        isOpen = function(path) return openDocumentPath() == path end,
    }
end

-- True for a file this plugin put in the library as a not-yet-downloaded book.
-- Inventory and bulk progress pull skip these: the device does not hold the
-- book, only its cover.
function Runtime:isLibraryPlaceholder(path)
    local book_id, known = Library.placeholderAt(self:getLibraryState(), path)
    if not book_id then return false end
    local a = lfs.attributes(path)
    return a ~= nil and a.size == known.size
end

-- isLibraryPlaceholder for a walk over many files: the records are indexed
-- once, when the walk starts. A file in the library folder with no record at
-- all is asked directly: a cover fetched just before KOReader closed has no
-- record yet (#2329), and is still not a book on the device.
function Runtime:libraryPlaceholderTest()
    local state = self:getLibraryState()
    local index = Library.placeholderIndex(state)
    local recorded = {}
    for _, known in pairs(state.books or {}) do
        if known.path then recorded[known.path] = true end
    end
    local root = self.settings and self.settings.library_root
    local prefix = type(root) == "string" and root ~= "" and root:gsub("/*$", "/") or nil
    return function(path)
        local known = index[path]
        if known then return lfs.attributes(path, "size") == known.size end
        if recorded[path] or not prefix or path:sub(1, #prefix) ~= prefix then return false end
        return Runtime.readPlaceholderId(path) ~= nil
    end
end

local function isoToTime(value)
    if type(value) ~= "string" then return nil end
    local y, mo, d, h, mi, s = value:match("^(%d%d%d%d)-(%d%d)-(%d%d)[T ](%d%d):(%d%d):(%d%d)")
    if not y then
        y, mo, d = value:match("^(%d%d%d%d)-(%d%d)-(%d%d)")
        h, mi, s = 12, 0, 0
    end
    if not y then return nil end
    return os.time({ year = tonumber(y), month = tonumber(mo), day = tonumber(d),
        hour = tonumber(h), min = tonumber(mi), sec = tonumber(s) })
end
Runtime._isoToTime = isoToTime

local function fileInfo(path)
    local a = lfs.attributes(path)
    if not a then return nil end
    return { size = a.size, mtime = a.modification }
end

-- Mirror the server's read status (and, for a cloud book, its progress) into
-- the book's KOReader sidecar, so the cover grid shows "finished" or a
-- progress bar. KOReader's own "on hold" is the reader's and is kept unless
-- the book was finished somewhere.
function Runtime:writeBookStatus(path, book, kind)
    if openDocumentPath() == path then return false end
    local ok, err = pcall(function()
        local doc_settings = DocSettings:open(path)
        local summary = doc_settings:readSetting("summary") or {}
        if not (summary.status == "abandoned" and book.read_status ~= "finished") then
            summary.status = Library.koreaderStatus(book.read_status)
        end
        doc_settings:saveSetting("summary", summary)
        if kind == "placeholder" then
            local progress = tonumber(book.progress)
            if progress and progress > 0 then
                doc_settings:saveSetting("percent_finished", progress)
            else
                doc_settings:delSetting("percent_finished")
            end
        end
        doc_settings:flush()
    end)
    if not ok then
        logger.warn("CWNGSync: could not write book status", path, err)
        return false
    end
    BookList.resetBookInfoCache(path)
    return true
end

function Runtime:fetchPlaceholder(client, book, path, timeouts)
    local temp = path .. ".cwngsync.part"
    local ok, _length, _checksum, reason, status = client:download_file(
        self.settings.username, self.settings.password, Device.model, self.device_id,
        "/syncs/library/books/" .. book.book_id .. "/placeholder", temp, timeouts or PLACEHOLDER_TIMEOUTS)
    if not ok then
        logger.warn("CWNGSync: placeholder download failed", book.book_id, reason)
        -- A book the server refuses is that book's; no answer is the server's.
        return false, nil, (status == nil or GATEWAY_ERRORS[status]) and "unanswered" or nil
    end
    local a = lfs.attributes(temp)
    if not a or a.size == 0 or a.size > PLACEHOLDER_MAX_BYTES
            or Runtime.readPlaceholderId(temp) ~= book.book_id then
        os.remove(temp)
        logger.warn("CWNGSync: server returned something that is not this book's placeholder", book.book_id)
        return false
    end
    -- The plan was made a moment ago; never let a placeholder land on a file
    -- that has since become something else (a book sent to this device).
    if lfs.attributes(path) and Runtime.readPlaceholderId(path) ~= book.book_id then
        os.remove(temp)
        return false
    end
    local renamed, rename_error = os.rename(temp, path)
    if not renamed then
        os.remove(temp)
        logger.warn("CWNGSync: could not place placeholder", path, rename_error)
        return false
    end
    -- "Last read" order: a never-opened cloud book sorts by when it joined the
    -- library, behind everything that has been read or sent.
    local when = isoToTime(book.added) or (os.time() - 365 * 24 * 3600)
    pcall(lfs.touch, path, when, when)
    BookList.resetBookInfoCache(path)
    if book.read_status ~= "unread" or (tonumber(book.progress) or 0) > 0 then
        self:writeBookStatus(path, book, "placeholder")
    end
    return true, fileInfo(path)
end

-- A rename, or a copy when the two folders are on different storage (a memory
-- card). Returns true, or nil and the reason, leaving the book where it was.
local function moveFile(from, to)
    local renamed, reason = os.rename(from, to)
    if renamed then return true end
    local before = lfs.attributes(from)
    if not before then return nil, reason end
    local temp = to .. ".cwngsync.part"
    local ok, copy_error = pcall(ffiUtil.copyFile, from, temp)
    if not ok or copy_error or lfs.attributes(temp, "size") ~= before.size then
        os.remove(temp)
        return nil, copy_error or reason
    end
    pcall(lfs.touch, temp, before.modification, before.modification)
    renamed, reason = os.rename(temp, to)
    if not renamed then
        os.remove(temp)
        return nil, reason
    end
    os.remove(from)
    return true
end

-- What a cover's sidecar holds when a sync is the only thing that wrote it:
-- writeBookStatus's status and progress, and the path KOReader adds itself.
-- The library's description, kept beside it, is a sync's too.
local STATUS_ONLY_KEYS = { doc_path = true, summary = true, percent_finished = true }
local STATUS_ONLY_SUMMARY = { status = true, modified = true }

-- Whether removing a cover may take its sidecar with it. Only when the sidecar
-- holds nothing but the status a sync wrote (left behind, it would put a stale
-- "finished" on the book if it came back). A position, highlights, notes or a
-- custom cover are the reader's: they may be the book's from when it was
-- downloaded here, and they stay.
local function sidecarIsOnlyStatus(path)
    local ok, only = pcall(function()
        local described = DocSettings:findCustomMetadataFile(path)
        if not described and not DocSettings:hasSidecarFile(path) then return false end
        if DocSettings:findCustomCoverFile(path) then return false end
        if described and not Descriptions.isOnlyFromLibrary(path) then return false end
        for key, value in pairs(DocSettings:open(path).data or {}) do
            if not STATUS_ONLY_KEYS[key] then return false end
            if key == "summary" then
                if type(value) ~= "table" then return false end
                for field in pairs(value) do
                    if not STATUS_ONLY_SUMMARY[field] then return false end
                end
            end
        end
        return true
    end)
    return ok and only == true
end

-- The book is in its own folder now, so its cover goes. What the reader had on
-- the cover (its place and notes from an earlier download) follows the book.
local function retireCover(cover, path)
    if DocSettings:hasSidecarFile(cover) and not DocSettings:hasSidecarFile(path) then
        pcall(DocSettings.updateLocation, cover, path)
    elseif sidecarIsOnlyStatus(cover) then
        pcall(DocSettings.updateLocation, cover)
    end
    os.remove(cover)
    local ok, ReadCollection = pcall(require, "readcollection")
    if ok then pcall(ReadCollection.updateItem, ReadCollection, cover, path) end
    BookList.resetBookInfoCache(cover)
end

-- A step runs up to minutes after the plan that chose it, one per tick, and
-- the reader may have opened, downloaded or replaced the book in between. Each
-- step that touches a file checks again that it is still the file the plan
-- saw; if not, it does nothing and the next sync decides afresh.
local function stillAsPlanned(self, action)
    local op = action.op
    local open = openDocumentPath()
    if op == "create_placeholder" then
        return lfs.attributes(action.path, "mode") == nil
    elseif op == "refresh_placeholder" or op == "remove_placeholder" then
        return open ~= action.path and Runtime.readPlaceholderId(action.path) == action.book_id
    elseif op == "remove_download" then
        return open ~= action.path
            and (action.checksum == nil or self:getDocumentContentDigest(action.path) == action.checksum)
    elseif op == "update_download" then
        return open ~= action.path and self:getDocumentContentDigest(action.path) == action.checksum
    elseif op == "move_download" then
        return open ~= action.from and lfs.attributes(action.path, "mode") == nil
    end
    return true
end

-- The server's file of a book, checked and waiting at `temp`. Returns its
-- digest, or nil, the reason for the reader and the HTTP status.
function Runtime:fetchBook(client, book_id, temp, timeouts)
    local ok, length, checksum, reason, status = client:download_file(
        self.settings.username, self.settings.password, Device.model, self.device_id,
        "/syncs/library/books/" .. book_id .. "/file", temp, timeouts)
    if not ok then return nil, reason, status end
    local a = lfs.attributes(temp)
    if not a or (length and a.size ~= length) then
        os.remove(temp)
        return nil, _("the download was incomplete")
    end
    local digest = self:getDocumentContentDigest(temp)
    if checksum and checksum ~= "" and digest ~= checksum then
        os.remove(temp)
        return nil, _("the downloaded file was damaged"), 200
    end
    return digest
end

-- Replacing a book takes two writes, the file and its sidecar, and the battery
-- can run out between them. What the second one has to do is written down
-- first, so that it can still be done before the book is next opened.
local function updateStore()
    return LuaSettings:open(DataStorage:getSettingsDir() .. "/cwngsync_update.lua")
end

local function updateInProgress()
    if shared.update == nil then shared.update = updateStore():readSetting("update") or false end
    return shared.update
end

local function noteUpdate(update)
    local store = updateStore()
    store:saveSetting("update", update)
    store:flush()
    shared.update = update
end

local function carryOver(data, update)
    BookUpdate.carryOver(data, update.by, function(item) return Annotations.idFor(item, update.document) end, update.to)
end

-- Bring the sidecar in line with the new file and check that it was written.
local function carrySidecarOver(update)
    local ok, done = pcall(function()
        local sidecar = DocSettings:open(update.path)
        carryOver(sidecar.data, update)
        sidecar:flush()
        return DocSettings:open(update.path).data.cwng_updated_to == update.to
    end)
    BookList.resetBookInfoCache(update.path)
    return ok and done
end

-- Finish an update that was cut short. Called before a book is opened, when
-- KOReader starts, and before a sync. Returns false while one is unfinished.
function Runtime:finishInterruptedUpdate()
    local update = updateInProgress()
    if not update then return true end
    local digest = lfs.attributes(update.path, "mode") and self:getDocumentContentDigest(update.path)
    if digest == update.to then
        -- KOReader is opening this very book: it has read the sidecar already
        -- and would write what it read over ours.
        -- Started with a file, KOReader calls it "///folder/book.epub".
        local file = self.ui and self.ui.document and self.ui.document.file
        local open = type(file) == "string" and file:gsub("//+", "/") == update.path and self.ui.doc_settings
        if open then carryOver(open.data, update) end
        if not carrySidecarOver(update) then return false end
        logger.info("CWNGSync: finished an interrupted update of", update.path)
    elseif digest == update.from then
        os.remove(update.path .. ".cwngsync.part")
    end
    noteUpdate(false)
    return true
end

-- The new file has to be on the storage before it takes the old one's name.
local function writeOut(path)
    pcall(function()
        local f = assert(io.open(path, "r+"))
        pcall(require("ffi/util").fsyncOpenedFile, f)
        f:close()
    end)
end

-- Put the server's newer copy of a downloaded book over the one here. The
-- place, highlights and settings are in the sidecar and stay; see
-- cwng_book_update.lua for what has to change in it.
function Runtime:updateDownload(client, action, timeouts)
    local path = action.path
    if not self:finishInterruptedUpdate() then return false end
    -- Not sent yet: it names the copy it was read in, so it goes first.
    local document = self:getDocumentDigest(path)
    if self:readPending()[document or ""] then return false, nil, "changed" end
    local _sidecar, location = DocSettings:findSidecarFile(path)
    -- KOReader files this sidecar under the file's digest, so it would not
    -- belong to the new copy.
    if location == "hash" then return true, { declined = true } end

    local temp = path .. ".cwngsync.part"
    local digest, reason, status = self:fetchBook(client, action.book_id, temp, timeouts)
    if not digest then
        logger.warn("CWNGSync: could not update book", action.book_id, reason)
        return false, nil, (status == nil or GATEWAY_ERRORS[status]) and "unanswered" or nil
    end
    -- The download took a while: the book may be open or changed by now.
    if not stillAsPlanned(self, action) then
        os.remove(temp)
        return false, nil, "changed"
    end
    local data = DocSettings:open(path).data
    local shift, first_gone = 0, false
    if self:wasReadHere(path) or BookUpdate.hasNotes(data) then
        shift, first_gone = BookUpdate.shift(BookUpdate.contentsOf(path), BookUpdate.contentsOf(temp))
        if not shift or not BookUpdate.canMove(data, shift, first_gone) then
            os.remove(temp)
            logger.info("CWNGSync: kept the copy of book", action.book_id,
                "because the server's has different contents and this one was read here")
            return true, { declined = true }
        end
    end
    local before = lfs.attributes(path)
    local update = location and { path = path, from = action.checksum, to = digest, document = document, by = shift }
    writeOut(temp)
    if update then noteUpdate(update) end
    local renamed, rename_error = os.rename(temp, path)
    if not renamed then
        os.remove(temp)
        if update then noteUpdate(false) end
        logger.warn("CWNGSync: could not place the updated book", path, rename_error)
        return false
    end
    -- It is the same book to "recently added" and "last read".
    if before then pcall(lfs.touch, path, before.access, before.modification) end
    if update and carrySidecarOver(update) then noteUpdate(false) end
    Descriptions.fileChanged(path)
    self:describeBook(client, action.book_id, path)
    BookList.resetBookInfoCache(path)
    logger.info("CWNGSync: updated library book", action.book_id)
    local info = fileInfo(path) or {}
    info.checksum = digest
    return true, info
end

-- timeouts: for a download step, the limits fetchPlaceholder passes on.
function Runtime:performLibraryAction(client, action, timeouts)
    local op = action.op
    if not stillAsPlanned(self, action) then
        logger.info("CWNGSync: library step skipped, the book changed since the sync planned it:",
            op, action.book_id)
        return false, nil, "changed"
    end
    if op == "create_placeholder" or op == "refresh_placeholder" then
        return self:fetchPlaceholder(client, action.book, action.path, timeouts)
    elseif op == "remove_placeholder" then
        local keep_sidecar = not sidecarIsOnlyStatus(action.path)
        local removed = os.remove(action.path)
        if removed then
            if not keep_sidecar then
                pcall(DocSettings.updateLocation, action.path)
            elseif action.to and not DocSettings:hasSidecarFile(action.to) then
                -- A retitled book: its notes wait under the name it comes back as.
                pcall(DocSettings.updateLocation, action.path, action.to)
            end
            BookList.resetBookInfoCache(action.path)
        end
        return removed ~= nil
    elseif op == "remove_download" then
        local removed = os.remove(action.path)
        if removed then
            -- The sidecar stays on purpose: position, highlights and notes
            -- come back if the book returns to this device.
            BookList.resetBookInfoCache(action.path)
            local ok_history, ReadHistory = pcall(require, "readhistory")
            if ok_history then pcall(ReadHistory.fileDeleted, ReadHistory, action.path) end
        end
        return removed ~= nil
    elseif op == "move_download" then
        local moved, reason = moveFile(action.from, action.path)
        if not moved then
            logger.warn("CWNGSync: could not move book", action.from, action.path, reason)
            return false
        end
        pcall(DocSettings.updateLocation, action.from, action.path)
        local ok_history, ReadHistory = pcall(require, "readhistory")
        if ok_history then pcall(ReadHistory.updateItem, ReadHistory, action.from, action.path) end
        local ok_collection, ReadCollection = pcall(require, "readcollection")
        if ok_collection then pcall(ReadCollection.updateItem, ReadCollection, action.from, action.path) end
        BookList.resetBookInfoCache(action.from)
        return true, fileInfo(action.path)
    elseif op == "adopt_download" then
        local info = fileInfo(action.path)
        if not info then return false end
        info.checksum = self:getDocumentContentDigest(action.path)
        if action.from and not DocSettings:hasSidecarFile(action.path) then
            -- A move whose record was lost may have lost its sidecar move too.
            pcall(DocSettings.updateLocation, action.from, action.path)
        end
        if action.cover and Runtime.readPlaceholderId(action.cover) == action.book_id then
            retireCover(action.cover, action.path)
        end
        return true, info
    elseif op == "update_download" then
        return self:updateDownload(client, action, timeouts and AUTOMATIC_UPDATE_TIMEOUTS)
    elseif op == "note_update" then
        local info = fileInfo(action.path)
        if not info then return false end
        info.checksum = self:getDocumentContentDigest(action.path)
        return true, info
    elseif op == "apply_status" then
        local known = self:getLibraryState().books[tostring(action.book_id)]
        return self:writeBookStatus(action.path, action.book, known and known.kind)
    elseif op == "conflict" then
        logger.warn("CWNGSync: library conflict for book", action.book_id, action.path, action.reason)
        return false
    elseif op == "release" or op == "forget" then
        return true
    end
    return false
end

-- The books of a folder, by name: files only, no dotfiles, no unfinished
-- downloads. `only_ours` leaves out those the server did not name, which in a
-- folder the reader chose are their own.
local function booksIn(folder, only_ours)
    local names = {}
    local ok, iterator, dir = pcall(lfs.dir, folder)
    if not ok then return names end
    for name in iterator, dir do
        if name:sub(1, 1) ~= "." and not name:find("%.part$")
                and (not only_ours or Library.isOurName(name))
                and lfs.attributes(Library.join(folder, name), "mode") == "file" then
            names[#names + 1] = name
        end
    end
    table.sort(names)
    return names
end

local ASIDE_MARK = ".cwng-account"

local function asideOwner(folder)
    local f = io.open(Library.join(folder, ASIDE_MARK), "rb")
    if not f then return nil end
    local owner = f:read("*a")
    f:close()
    return owner
end

-- The folder that holds, or will hold, `owner`'s books while the device uses
-- another account. It is named after the account's username; a mark inside
-- records the whole account, server included, so a namesake on another server
-- never gets these books back (their names carry this server's book ids). A
-- folder of that name belonging to someone else leaves this one a numbered
-- name. It lies beside `home`, the folder the books were in. With `create`, a
-- missing folder is made; without, nil when there is none.
function Runtime:asideFolderOf(home, owner, create)
    local base = Library.asideFolder(home, owner)
    for n = 1, 9 do
        local folder = n == 1 and base or string.format("%s (%d)", base, n)
        if not util.directoryExists(folder) then
            if not create then return nil end
            util.makePath(folder)
            local f = io.open(Library.join(folder, ASIDE_MARK), "wb")
            if not f then return nil end
            f:write(owner)
            f:close()
            return folder
        elseif asideOwner(folder) == owner then
            return folder
        end
    end
    return nil
end

-- The home lists every book in the library folder, so on a new account the
-- previous one's books would show up in it, and their names (which carry the
-- other server's book ids) could collide with the new account's. They leave
-- the folder, sidecars, history and collections following, for one named
-- after the account they came from. A stray cover is not a book and stays, as
-- does a book open right now (move_download refuses it: KOReader would write
-- its sidecar back here).
-- With a folder of their own for downloaded books, the library folder can still
-- hold one that could not move there. Books that stay behind in that folder are
-- remembered as the earlier account's (rememberLeftBooks), all of them while its
-- memory card is out: setAsideReturnedBooks moves them on a later sync.
-- Returns that folder and the paths that were moved.
function Runtime:setAsideBooksOf(previous_owner, client)
    local root, home = self:getLibraryRoot(), self:getBooksFolder()
    local away = home ~= root and self:booksFolderAway()
    local aside_home = away and root or home
    local aside = self:asideMover(client, aside_home)
    for _, name in ipairs(booksIn(root)) do
        aside.move(root, name, previous_owner)
    end
    if away then
        self:rememberLeftBooks({}, previous_owner)
    elseif home ~= root then
        local left = {}
        local known = self:leftBooksIn(home)
        for _, name in ipairs(booksIn(home, true)) do
            local owner = known and known.names[name] or previous_owner
            if not aside.move(home, name, owner) then left[name] = owner end
        end
        self:rememberLeftBooks(left)
    end
    return aside.folder, aside.moved
end

-- Moves books into the folder named after their account, beside `home`.
-- move() answers false for a book that is still where it was.
function Runtime:asideMover(client, home)
    local mover = { moved = {} }
    local exists = function(path) return lfs.attributes(path, "mode") ~= nil end
    function mover.move(folder, name, owner)
        local path = Library.join(folder, name)
        if Runtime.readPlaceholderId(path) then return true end
        local aside = self:asideFolderOf(home, owner, true)
        local target = aside and Library.freeName(aside, name, exists)
        local ok_call, done = false, false
        if target then
            ok_call, done = pcall(self.performLibraryAction, self, client,
                { op = "move_download", from = path, path = target })
        end
        if not (ok_call and done) then
            logger.warn("CWNGSync: could not set aside", path)
            return false
        end
        mover.folder = mover.folder or aside
        mover.moved[#mover.moved + 1] = path
        return true
    end
    return mover
end

-- What other accounts left in the folder for downloaded books:
-- { folder, names = { [name] = owner }, owner = whose every other book there is }.
function Runtime:leftBooksIn(folder)
    local left = self.settings.books_left_by
    return left and left.folder == folder and left or nil
end

-- `everything_of`: the folder is away, so which books are in it is not known.
-- The first account to leave while it is away is the one they belong to.
function Runtime:rememberLeftBooks(names, everything_of)
    local folder = self:getBooksFolder()
    if everything_of then
        local left = self:leftBooksIn(folder) or { folder = folder, names = {} }
        left.owner = left.owner or everything_of
        self.settings.books_left_by = left
    elseif next(names) then
        self.settings.books_left_by = { folder = folder, names = names }
    elseif self:leftBooksIn(folder) then
        self.settings.books_left_by = nil
    end
    G_reader_settings:saveSetting(self.settings_key, self.settings)
end

-- Books an earlier account left in the folder for downloaded books, because its
-- memory card was out or a book was in use. Only that folder is looked at: the
-- library folder holds the present account's own. A book that still cannot move
-- stays remembered.
-- Returns as setAsideBooksOf does, or nil when nothing was waiting.
function Runtime:setAsideReturnedBooks(client)
    local home = self:getBooksFolder()
    local known = self:leftBooksIn(home)
    if not known or home == self:getLibraryRoot() or self:booksFolderAway() then return nil end
    local current = self:getLibraryState().owner
    local aside, left = self:asideMover(client, home), {}
    for _, name in ipairs(booksIn(home, true)) do
        local owner = known.names[name] or known.owner
        if owner and owner ~= current and not aside.move(home, name, owner) then left[name] = owner end
    end
    self:rememberLeftBooks(left)
    return aside.folder, aside.moved
end

-- The device is back on an account whose books were set aside: they return
-- to the library folder, where the sync that follows recognises each one
-- still matching the server's file as downloaded, and a sent book is on the
-- home again. A name the new home already uses keeps its book in the folder,
-- which goes once it is empty.
-- Returns the paths the books returned to.
function Runtime:bringBackBooksOf(owner, client)
    local returned = {}
    local root = self:getBooksFolder()
    -- Beside the library folder when they were set aside before the reader
    -- chose a folder for downloaded books.
    local aside = self:asideFolderOf(root, owner, false)
        or self:asideFolderOf(self:getLibraryRoot(), owner, false)
    if not aside or not util.directoryExists(root) then return returned end
    for _, name in ipairs(booksIn(aside)) do
        local target = Library.join(root, name)
        local ok_call, done = pcall(self.performLibraryAction, self, client,
            { op = "move_download", from = Library.join(aside, name), path = target })
        if ok_call and done then
            returned[#returned + 1] = target
        else
            logger.warn("CWNGSync: could not bring back", name)
        end
    end
    if #booksIn(aside) == 0 then
        os.remove(Library.join(aside, ASIDE_MARK))
        os.remove(aside)
    end
    return returned
end

-- The user's shelves as KOReader collections, cloud books included, so a
-- shelf chosen on the website is one tap away on the device.
function Runtime:applyLibraryCollections(books, shelves)
    local ok, ReadCollection = pcall(require, "readcollection")
    if not ok or type(ReadCollection.coll) ~= "table" then return end
    local state = self:getLibraryState()
    local existing = {}
    for name in pairs(ReadCollection.coll) do existing[name] = true end
    local plan = Library.collectionPlan(books, shelves, self:getLibraryRoot(),
        state.collections, existing, state.books)
    -- Only files that exist can be collected (a cover that failed to arrive
    -- is added on a later sync), and the signature covers exactly those, so a
    -- sync that finally delivers them is not mistaken for "nothing changed".
    local signature = {}
    for _, collection in ipairs(plan.collections) do
        local present = {}
        for _, file in ipairs(collection.files) do
            if lfs.attributes(file, "mode") == "file" then present[#present + 1] = file end
        end
        collection.files = present
        signature[#signature + 1] = collection.name .. "=" .. table.concat(present, "|")
    end
    signature = table.concat(signature, "\n")
    local in_place = signature == state.collections_signature and #plan.remove == 0
    for _, collection in ipairs(plan.collections) do
        local current = ReadCollection.coll[collection.name]
        local count = 0
        for _ in pairs(current or {}) do count = count + 1 end
        if not current or count ~= #collection.files then in_place = false end
    end
    if in_place then return end
    local updated = {}
    for _, name in ipairs(plan.remove) do
        if ReadCollection.coll[name] then
            ReadCollection:removeCollection(name)
            updated[name] = true
        end
    end
    for _, collection in ipairs(plan.collections) do
        if ReadCollection.coll[collection.name] then
            -- Same collection, fresh membership; its sort settings stay.
            ReadCollection.coll[collection.name] = {}
        else
            ReadCollection:addCollection(collection.name)
        end
        for _, file in ipairs(collection.files) do
            ReadCollection:addItem(file, collection.name)
        end
        updated[collection.name] = true
    end
    if next(updated) then
        local written, err = pcall(ReadCollection.write, ReadCollection, updated)
        if not written then
            logger.warn("CWNGSync: could not write shelf collections", err)
            return
        end
    end
    state.collections = plan.managed
    state.collections_signature = signature
end

-- The per-account "[CWNG xxxx]" collections the older inventory-based shelf
-- sync made are replaced by the library's own; drop them once.
function Runtime:retireSnapshotCollections()
    local snapshot_state = G_reader_settings:readSetting("cwngsync_collection_state")
    if type(snapshot_state) ~= "table" or next(snapshot_state) == nil then return end
    local ok, ReadCollection = pcall(require, "readcollection")
    if not ok or type(ReadCollection.coll) ~= "table" then return end
    local updated = {}
    for _, scope in pairs(snapshot_state) do
        for _, name in pairs(type(scope) == "table" and scope.names or {}) do
            if ReadCollection.coll[name] then
                ReadCollection:removeCollection(name)
                updated[name] = true
            end
        end
    end
    if next(updated) then pcall(ReadCollection.write, ReadCollection, updated) end
    G_reader_settings:delSetting("cwngsync_collection_state")
end

-- The list the library home shows. While a sync applies a new list it is
-- that one, so covers appear as they arrive during a first fill instead of
-- after the last one (#2329); otherwise the list last applied. The new list
-- is kept out of the saved state until the sync finishes: saved earlier, it
-- would be paired with the previous revision.
function Runtime:libraryCatalog()
    local filling = shared.filling
    if filling and filling.token == shared.running then
        return filling.books, filling.shelves
    end
    local state = self:getLibraryState()
    return state.manifest, state.shelves
end

-- The real books in `folder`: { name, tracked }. One the library does not track
-- was sent to this device or has left the chosen shelves.
function Runtime:realBooksIn(folder)
    local known_at = {}
    for _, known in pairs(self:getLibraryState().books) do known_at[known.path] = known end
    local found = {}
    for _, name in ipairs(booksIn(folder, folder ~= self:getLibraryRoot())) do
        local path = Library.join(folder, name)
        local known = known_at[path]
        if known and known.kind == "downloaded" or not known and not Runtime.readPlaceholderId(path) then
            found[#found + 1] = { name = name, tracked = known ~= nil }
        end
    end
    return found
end

-- For a change of folder: of a plan's steps the ones that move a book, then
-- the books in the old folder that the library does not track.
function Runtime:bookMoves(actions, old_folder)
    local moves = {}
    for _, action in ipairs(actions) do
        if action.op == "move_download" then moves[#moves + 1] = action end
    end
    for _, book in ipairs(self:realBooksIn(old_folder)) do
        if not book.tracked then
            moves[#moves + 1] = { op = "move_download", from = Library.join(old_folder, book.name),
                path = Library.join(self:getBooksFolder(), book.name) }
        end
    end
    return moves
end

-- Downloaded books are kept in `folder` from now on, and those on the device
-- move there with their sidecars. A book that cannot move now (open, or its
-- name is taken) stays readable where it is; later syncs try it again.
-- Returns false and the reason when the folder cannot be used.
-- on_done(moved, left) follows once the books have moved.
function Runtime:setBooksFolder(folder, on_done)
    if shared.running then return false, _("the library is being updated. Try again in a moment") end
    folder = folder:gsub("(.)/+$", "%1")
    local old = self:getBooksFolder()
    if folder == old then return true end
    local probe = Library.join(folder, ".cwngsync-test")
    local f = io.open(probe, "wb")
    if not f then return false, _("KOReader cannot write to that folder") end
    f:close()
    os.remove(probe)

    self.settings.books_folder = folder ~= self:getLibraryRoot() and folder or nil
    -- The library made its folder KOReader's home, so KOReader's own file
    -- browser follows to the folder with the books.
    if G_reader_settings:readSetting("home_dir") == old then
        G_reader_settings:saveSetting("home_dir", folder)
    end
    G_reader_settings:saveSetting(self.settings_key, self.settings)
    pcall(G_reader_settings.flush, G_reader_settings)

    -- Books another account left in that folder make room before ours arrive.
    self:setAsideReturnedBooks(self:newSyncClient())

    local token = {}
    shared.running = token
    local state = self:getLibraryState()
    self:applyLibraryManifest(state.manifest, state.revision, token,
        { only_moves = true, moved_from = old, interactive = false },
        function(ok, summary)
            if shared.running ~= token then return end
            shared.running = nil
            if shared.progress then
                UIManager:close(shared.progress)
                shared.progress = nil
            end
            if on_done then on_done(ok and summary.succeeded or 0, #self:realBooksIn(old)) end
        end, state.shelves)
    return true
end

-- The plan with the whole-book downloads last, and no more of them than an
-- automatic sync may do. Returns the steps and how many are such downloads.
local function updatesLast(actions, automatic)
    local steps, updates = {}, {}
    for _, action in ipairs(actions) do
        if action.op ~= "update_download" then
            steps[#steps + 1] = action
        elseif not automatic or #updates < AUTOMATIC_UPDATES and not openDocumentPath()
                and (tonumber(action.book.size) or 0) <= AUTOMATIC_UPDATE_MAX_BYTES then
            updates[#updates + 1] = action
        end
    end
    for _, action in ipairs(updates) do steps[#steps + 1] = action end
    return steps, #updates
end

function Runtime:applyLibraryManifest(books, revision, token, opts, done, shelves)
    local state = self:getLibraryState()
    local root = self:getLibraryRoot()
    local actions = Library.plan(books, state, root, self:libraryProbe(),
        self:getBooksFolder(), self:booksFolderAway())
    if opts.only_moves then actions = self:bookMoves(actions, opts.moved_from) end
    local automatic = isAutomatic(opts)
    local updates, updated = 0, 0
    actions, updates = updatesLast(actions, automatic)
    local client = self:newSyncClient()
    shared.filling = { token = token, books = books, shelves = shelves }
    local changed = {}
    local adding = 0
    for _, action in ipairs(actions) do
        if action.op == "create_placeholder" then adding = adding + 1 end
    end
    local show_progress = adding >= PROGRESS_MIN_BOOKS and showsProgress(self, opts)
    local timeouts = automatic and AUTOMATIC_TIMEOUTS or nil
    local stop_after = automatic and AUTOMATIC_STOP_AFTER_FAILED_DOWNLOADS or STOP_AFTER_FAILED_DOWNLOADS
    local added = 0
    if show_progress then
        showProgress(T(_("Adding %1 books to your library…"), adding))
    end

    local index = 0
    local succeeded, failed, failed_downloads_in_a_row = 0, 0, 0
    local unsaved, quick_steps = 0, 0
    -- The list is recorded as applied either way: the next sync plans against
    -- it again, so whatever did not happen now happens then.
    local function finish(ok, summary)
        state.revision = revision
        state.manifest = books
        state.shelves = shelves
        shared.filling = nil
        local ok_collections, collections_error = pcall(self.applyLibraryCollections, self, books, shelves)
        if not ok_collections then
            logger.warn("CWNGSync: shelf collections failed", collections_error)
        end
        self:saveLibraryState()
        self:refreshLibraryViews(changed)
        done(ok, summary)
    end
    local step
    local function stepOnce()
        if shared.running ~= token then return end
        index = index + 1
        local action = actions[index]
        if not action then
            finish(true, { actions = #actions, succeeded = succeeded, failed = failed })
            return
        end
        local downloads = DOWNLOADING_OPS[action.op]
        if downloads and not NetworkMgr:isConnected() then
            logger.warn("CWNGSync: library sync stopped, the network went away after", index - 1, "steps")
            finish(false, _("the network went away; the rest comes on the next sync"))
            return
        end
        if action.op == "update_download" then
            updated = updated + 1
            if opts.interactive and updates > 1 then
                showProgress(T(_("Updating changed books: %1 of %2"), updated, updates))
            end
        end
        local ok_call, ok, info, why = pcall(self.performLibraryAction, self, client, action, timeouts)
        ok = ok_call and ok
        if not ok_call then logger.warn("CWNGSync: library action failed", action.op, ok) end
        Library.record(state, action, ok, info)
        if ok then
            succeeded = succeeded + 1
            -- A whole book is not worth downloading twice.
            unsaved = action.op == "update_download" and SAVE_EVERY_STEPS or unsaved + 1
            if action.op == "create_placeholder" then added = added + 1 end
            if action.path then changed[#changed + 1] = action.path end
            if action.from then changed[#changed + 1] = action.from end
        elseif action.op ~= "conflict" then
            failed = failed + 1
        end
        if downloads and why ~= "changed" then
            failed_downloads_in_a_row = why == "unanswered" and failed_downloads_in_a_row + 1 or 0
            if failed_downloads_in_a_row >= stop_after then
                -- Each attempt holds the screen for its timeouts: a server that
                -- stopped answering must not cost that for every book left.
                logger.warn("CWNGSync: library sync stopped after", failed_downloads_in_a_row,
                    "downloads failed in a row")
                finish(false, _("the server stopped answering; the rest comes on the next sync"))
                return
            end
        end
        -- A record lost to a crash costs fetching that cover again, and
        -- leaves the cover counted as a book until then.
        if unsaved >= SAVE_EVERY_STEPS then
            self:saveLibraryState()
            unsaved = 0
        end
        -- Show covers as they arrive rather than all at the end.
        if #changed >= 18 then
            self:refreshLibraryViews(changed)
            changed = {}
        end
        if show_progress and action.op == "create_placeholder" and added > 0
                and added % PROGRESS_EVERY_STEPS == 0 and added < adding then
            showProgress(T(_("Adding books to your library: %1 of %2"), added, adding))
        end
        if opts.only_moves and index % MOVES_PER_NOTICE == 0 then
            showProgress(T(_("Moving your books: %1 of %2"), index, #actions))
        end
        quick_steps = quick_steps + 1
        if downloads or quick_steps >= QUICK_STEPS_PER_PAUSE then
            quick_steps = 0
            UIManager:scheduleIn(STEP_PAUSE_SECONDS, step)
        else
            UIManager:nextTick(step)
        end
    end
    -- As with the list's callback: an error in a step ends the sync rather
    -- than leaving it marked as running for good.
    step = function()
        local ran, err = pcall(stepOnce)
        if not ran then
            logger.warn("CWNGSync: library sync failed", err)
            done(false, _("something went wrong while updating the library"))
        end
    end
    step()
end

-- opts: interactive (show outcome, may bring Wi-Fi up), force (ignore the
-- interval and the revision shortcut), after_setup (the first fill after
-- connecting: no notice at the end, but with Sync now's long limits), on_done(ok, summary).
-- Every other sync is automatic and gets AUTOMATIC_TIMEOUTS.
function Runtime:syncLibrary(opts)
    opts = opts or {}
    if opts.interactive or opts.after_setup then Reach.tryNow() end
    if not self:libraryEnabled() then return end
    if shared.running then return end
    if not NetworkMgr:isConnected() then
        if opts.interactive then
            NetworkMgr:runWhenConnected(function() self:syncLibrary(opts) end)
        end
        return
    end
    local now = os.time()
    if not opts.force and shared.last_sync and now - shared.last_sync < LIBRARY_SYNC_INTERVAL then
        return
    end
    local root = self:getLibraryRoot()
    if not root then return end
    if not util.directoryExists(root) then util.makePath(root) end
    if not util.directoryExists(root) then
        logger.warn("CWNGSync: cannot create library folder", root)
        return
    end

    local token = {}
    shared.running = token
    local state = self:getLibraryState()
    local client = self:newSyncClient()
    local previous_owner = state.owner
    local returned_aside, returned_books = self:setAsideReturnedBooks(client)
    if returned_books and #returned_books > 0 then
        self:refreshLibraryViews(returned_books)
        UIManager:show(InfoMessage:new{ text = asideText(returned_aside) })
    end
    local leaving = Library.handover(state, self:accountOwner(), self:libraryProbe())
    if leaving then
        -- Another account's covers go before this one's arrive; its downloaded
        -- books stay on the device, set aside in a folder of their own.
        local cleared = {}
        for _, action in ipairs(leaving) do
            local ok_call, ok = pcall(self.performLibraryAction, self, client, action)
            Library.record(state, action, ok_call and ok)
            if ok_call and ok then cleared[#cleared + 1] = action.path end
        end
        local aside, moved = self:setAsideBooksOf(previous_owner, client)
        for _, path in ipairs(moved) do cleared[#cleared + 1] = path end
        local returned = self:bringBackBooksOf(state.owner, client)
        for _, path in ipairs(returned) do cleared[#cleared + 1] = path end
        logger.info("CWNGSync: library handed over to a new account;", #leaving, "books of the previous one cleared,",
            #moved, "files set aside,", #returned, "brought back")
        self:saveLibraryState()
        self:refreshLibraryViews(cleared)
        local told = {}
        if #moved > 0 then
            told[#told + 1] = asideText(aside)
        end
        if #returned > 0 then
            told[#told + 1] = _("The books this account had on the device before are back in the library.")
        end
        if #told > 0 then
            UIManager:show(InfoMessage:new{ text = table.concat(told, "\n\n") })
        end
    end
    local books = {}
    local shelves = {}
    local pages = 0
    local cursors_seen = {}

    local function done(ok, summary)
        if shared.running ~= token then return end
        shared.running = nil
        -- A failed automatic sync waits the interval too: the next wake or
        -- file browser would otherwise hold the screen again at once (#2329).
        if ok or isAutomatic(opts) then shared.last_sync = os.time() end
        if shared.progress then
            UIManager:close(shared.progress)
            shared.progress = nil
        end
        if ok then self:indexLibraryBooks() end
        if opts.interactive then
            if ok and type(summary) == "table" and (summary.failed or 0) > 0 then
                UIManager:show(InfoMessage:new{
                    text = T(_("Your library is updated, except %1 books. They are tried again on the next sync."),
                        summary.failed),
                    timeout = 4,
                })
            elseif ok then
                UIManager:show(InfoMessage:new{ text = _("Your library is up to date."), timeout = 2 })
            else
                UIManager:show(InfoMessage:new{
                    text = T(_("Could not update your library: %1"), summary or _("no response from server")),
                    timeout = 5,
                })
            end
        end
        if opts.on_done then opts.on_done(ok, summary) end
    end

    -- Runs `f` once KOReader has had a chance to read input, still ending the
    -- sync on an error as the request's own callback does.
    local function later(f)
        UIManager:scheduleIn(STEP_PAUSE_SECONDS, function()
            if shared.running ~= token then return end
            local ran, err = pcall(f)
            if not ran then
                logger.warn("CWNGSync: library sync failed", err)
                done(false, _("something went wrong while updating the library"))
            end
        end)
    end

    local function fetch(cursor)
        pages = pages + 1
        -- "Nothing changed" is only an answer for a device that still has the
        -- list: KOReader's settings write fails without a word on a full
        -- disk, and the records can outlive the list they were planned from.
        local if_revision = (cursor == nil and not opts.force and type(state.manifest) == "table")
            and state.revision or nil
        local function onPage(ok, body, reason)
                if shared.running ~= token then return end
                if not ok or type(body) ~= "table" then
                    logger.warn("CWNGSync: library manifest failed", reason)
                    done(false, reason)
                    return
                end
                if body.unchanged then
                    -- Applied as an empty list, it would remove every book.
                    if if_revision == nil then
                        logger.warn("CWNGSync: the server said nothing changed without being asked")
                        done(false, _("the server's list of books did not arrive"))
                        return
                    end
                    -- Nothing changed on the server; still reconcile the disk
                    -- (a book deleted on the device comes back as a cover).
                    later(function()
                        self:applyLibraryManifest(state.manifest, state.revision, token, opts, done,
                            state.shelves)
                    end)
                    return
                end
                if type(body.shelves) == "table" then shelves = body.shelves end
                for _, book in ipairs(body.books or {}) do books[#books + 1] = book end
                if body.next_cursor then
                    local cursor_key = tostring(body.next_cursor)
                    if cursors_seen[cursor_key] or pages >= MAX_MANIFEST_PAGES then
                        logger.warn("CWNGSync: library manifest did not finish after", pages, "pages")
                        done(false, _("the server's list of books did not finish"))
                        return
                    end
                    cursors_seen[cursor_key] = true
                    local total = tonumber(body.total)
                    if showsProgress(self, opts) and total and total > LIBRARY_PAGE_SIZE then
                        showProgress(T(_("Getting your library list: %1 of %2 books"), #books, total))
                    end
                    -- A page is a blocking request without Turbo: handing the
                    -- next one to the loop lets a tap through between pages,
                    -- instead of holding the screen for the whole list (#2329).
                    later(function() fetch(body.next_cursor) end)
                    return
                end
                local revision = body.revision
                later(function()
                    self:applyLibraryManifest(books, revision, token, opts, done, shelves)
                end)
            end
        client:get_library(self.settings.username, self.settings.password, Device.model,
            self.device_id, cursor, if_revision, LIBRARY_PAGE_SIZE,
            isAutomatic(opts) and AUTOMATIC_TIMEOUTS or nil,
            function(ok, body, reason)
                -- An error in here would end the request's coroutine without a
                -- word and leave this sync marked as running: the library would
                -- not sync again until KOReader restarted. It ends the sync.
                local ran, err = pcall(onPage, ok, body, reason)
                if not ran then
                    logger.warn("CWNGSync: library sync failed", err)
                    done(false, _("something went wrong while updating the library"))
                end
            end)
    end
    fetch(nil)
end

-- Gives a book that just arrived the library's description, when its file has
-- none (#3232). Without an answer, or from a server older than v4.1.90, the
-- book simply stays without one.
function Runtime:describeBook(client, book_id, path)
    if openDocumentPath() == path then return false end
    return Descriptions.save(path, function()
        local temp = path .. ".cwngsync.description.part"
        local ok = client:download_file(
            self.settings.username, self.settings.password, Device.model, self.device_id,
            "/syncs/library/books/" .. book_id .. "/description", temp, DESCRIPTION_TIMEOUTS)
        if not ok then return nil end
        local file = io.open(temp, "rb")
        local body = file and file:read("*a")
        if file then file:close() end
        os.remove(temp)
        local parsed, answer = pcall(Json.decode, body)
        return parsed and type(answer) == "table" and answer.description or nil
    end)
end

-- Download the real book over its placeholder, or into the reader's own folder
-- for books, where it replaces no file of theirs. Synchronous: the reader
-- tapped this book and is waiting for it. Returns true and where the book is,
-- or false and the reason. `later` leaves redrawing the library to the caller,
-- which downloads several: each redraw restarts KOReader's cover extraction,
-- and one started per book left the earlier books without a cover.
function Runtime:downloadLibraryBook(book_id, cover, title, later)
    Reach.tryNow()
    local client = self:newSyncClient()
    local path = cover
    local folder = self:getBooksFolder()
    if folder ~= self:getLibraryRoot() then
        if self:booksFolderAway() then return false, Runtime.missingFolderText(folder) end
        path = Library.join(folder, cover:match("[^/]+$"))
    end
    local temp = path .. ".cwngsync.part"
    local digest, reason = self:fetchBook(client, book_id, temp)
    if not digest then return false, reason end
    if path ~= cover and lfs.attributes(path, "mode") and self:getDocumentContentDigest(path) ~= digest then
        path = Library.freeName(folder, cover:match("[^/]+$"),
            function(candidate) return lfs.attributes(candidate, "mode") ~= nil end) or path
    end
    local renamed, rename_error = os.rename(temp, path)
    if not renamed then
        os.remove(temp)
        return false, rename_error
    end
    pcall(lfs.touch, path)
    if path ~= cover then retireCover(cover, path) end
    self:describeBook(client, book_id, path)
    BookList.resetBookInfoCache(path)

    local state = self:getLibraryState()
    local book = { book_id = book_id }
    for _, entry in ipairs(state.manifest or {}) do
        if entry.book_id == book_id then book = entry break end
    end
    local info = fileInfo(path) or {}
    info.checksum = digest
    Library.record(state, { op = "download", book_id = book_id, path = path, book = book }, true, info)
    self:saveLibraryState()
    self:startCopyAtSavedPlace(path)
    if not later then self:refreshLibraryViews({ path }) end
    logger.info("CWNGSync: downloaded library book", book_id, title)
    return true, path
end

-- Book `sent_id`, sent from the website, was installed at `installed.path`. See
-- Library.noteDelivered.
function Runtime:noteDelivered(installed, sent_id)
    local state = self:getLibraryState()
    local info = fileInfo(installed.path) or {}
    info.checksum = installed.checksum
    local cover = Library.join(self:getLibraryRoot(), installed.path:match("[^/]+$"))
    local book_id = Library.noteDelivered(state, installed.path, info, os.date("!%Y-%m-%dT%H:%M:%SZ"), cover, sent_id)
    if book_id then
        if cover ~= installed.path and Runtime.readPlaceholderId(cover) == book_id then
            retireCover(cover, installed.path)
        end
        self:saveLibraryState()
        self:describeBook(self:newSyncClient(), book_id, installed.path)
    end
end

local function manifestTitle(state, book_id, path)
    for _, entry in ipairs(state.manifest or {}) do
        if entry.book_id == book_id and type(entry.title) == "string" then return entry.title end
    end
    return (path:match("([^/]+)$") or path):gsub("%s*%[%d+%]%.%w+$", "")
end

-- The cloud books among `paths`, in the order given: { book_id, path, title }
-- for each file that is still the cover of a book not on this device.
function Runtime:libraryPlaceholdersIn(paths)
    local state = self:getLibraryState()
    local ids = {}
    for id, known in pairs(state.books or {}) do
        if known.kind == "placeholder" and known.path then ids[known.path] = id end
    end
    local books = {}
    for _, path in ipairs(paths) do
        local id = ids[path]
        local a = id and lfs.attributes(path)
        if a and a.size == state.books[id].size then
            local book_id = tonumber(id)
            books[#books + 1] = { book_id = book_id, path = path, title = manifestTitle(state, book_id, path) }
        end
    end
    return books
end

-- Download the cloud books the reader picked in one go (#2530), one per step
-- of the UI loop so a tap still gets through between them. A book that fails
-- does not stop the rest, but STOP_AFTER_FAILED_DOWNLOADS failures in a row
-- do: the server or the network is gone, and every remaining book would only
-- wait out its timeouts. A book that arrived some other way meanwhile (sent
-- from the website, opened) is left as it is. `on_done(downloaded, failed,
-- not_tried)` is for tests; `failed` lists { title, reason }.
function Runtime:downloadLibraryBooks(books, on_done)
    local downloaded, failed, in_a_row, i, arrived = 0, {}, 0, 0, {}
    local function finish(not_tried)
        if shared.progress then UIManager:close(shared.progress) shared.progress = nil end
        if #arrived > 0 then self:refreshLibraryViews(arrived) end
        local text
        if #failed == 0 then
            text = T(N_("Downloaded 1 book.", "Downloaded %1 books.", downloaded), downloaded)
        else
            local titles = {}
            for n, f in ipairs(failed) do
                if n > 5 then
                    titles[#titles + 1] = T(_("and %1 more"), #failed - 5)
                    break
                end
                titles[#titles + 1] = f.title
            end
            text = T(_("Downloaded %1 of %2 books.\n\nCould not download:\n%3\n\n%4"),
                downloaded, #books, table.concat(titles, "\n"),
                require("CWNGSyncClient").plainReason(failed[#failed].reason))
            if not_tried > 0 then
                text = text .. "\n\n" .. T(N_("Stopped with 1 book left. Check that Wi-Fi is on and try again.",
                    "Stopped with %1 books left. Check that Wi-Fi is on and try again.", not_tried), not_tried)
            end
        end
        UIManager:show(InfoMessage:new{ text = text })
        if downloaded > 0 then
            UIManager:scheduleIn(1, function() self:reportInventory(false, false) end)
        end
        if on_done then on_done(downloaded, failed, not_tried) end
    end
    local function step()
        i = i + 1
        local book = books[i]
        if not book then return finish(0) end
        if #self:libraryPlaceholdersIn({ book.path }) == 0 then
            return UIManager:scheduleIn(STEP_PAUSE_SECONDS, step)
        end
        showProgress(T(_("Downloading %1 of %2: %3"), i, #books, book.title))
        if UIManager.forceRePaint then UIManager:forceRePaint() end
        local ok, result = self:downloadLibraryBook(book.book_id, book.path, book.title, true)
        if ok then
            downloaded, in_a_row = downloaded + 1, 0
            arrived[#arrived + 1] = result
        else
            failed[#failed + 1] = { title = book.title, reason = result }
            in_a_row = in_a_row + 1
            if in_a_row >= STOP_AFTER_FAILED_DOWNLOADS then return finish(#books - i) end
        end
        UIManager:scheduleIn(STEP_PAUSE_SECONDS, step)
    end
    NetworkMgr:runWhenConnected(step)
end

-- The row "Download N books" at the top of KOReader's select-mode menu (the
-- "+" in the file browser's title bar), for the cloud books among the files
-- selected. Nil when none of them is one.
function Runtime:selectionDownloadRow(file_manager)
    if not self:libraryEnabled() or type(file_manager.selected_files) ~= "table" then return nil end
    local paths = {}
    for path, selected in pairs(file_manager.selected_files) do
        if selected then paths[#paths + 1] = path end
    end
    table.sort(paths)
    local books = self:libraryPlaceholdersIn(paths)
    if #books == 0 then return nil end
    return {
        {
            text = T(N_("Download 1 book", "Download %1 books", #books), #books),
            callback = function()
                UIManager:close(file_manager.plus_dialog)
                if file_manager.onToggleSelectMode then file_manager:onToggleSelectMode() end
                self:downloadLibraryBooks(books)
            end,
        },
    }
end

-- KOReader 2025.10 and later build that menu in getPlusDialogButtons; an
-- older one has no place for the row, and tapping each cover still works.
function Runtime:installSelectionHook()
    shared.plugin = self
    local ok, FileManager = pcall(require, "apps/filemanager/filemanager")
    if not ok or type(FileManager) ~= "table" or type(FileManager.getPlusDialogButtons) ~= "function"
            or FileManager._cwngsync_original_getPlusDialogButtons then
        return
    end
    local original = FileManager.getPlusDialogButtons
    FileManager._cwngsync_original_getPlusDialogButtons = original
    FileManager.getPlusDialogButtons = function(file_manager, ...)
        local title, buttons = original(file_manager, ...)
        local plugin = shared.plugin
        if plugin and file_manager.selected_files and type(buttons) == "table" then
            local row_ok, row = pcall(plugin.selectionDownloadRow, plugin, file_manager)
            if row_ok and row then
                table.insert(buttons, 1, {})
                table.insert(buttons, 1, row)
            elseif not row_ok then
                logger.warn("CWNGSync: selection menu row failed", row)
            end
        end
        return title, buttons
    end
end

-- Called in place of opening `file`. Returns true when `file` is a cloud book
-- and this function took over (it opens the real book itself once it is here).
function Runtime:openLibraryPlaceholder(file, open_real)
    if not self:isConfigured() then return false end
    local state = self:getLibraryState()
    local book_id, known = Library.placeholderAt(state, file)
    if not book_id then return false end
    local a = lfs.attributes(file)
    if not a or a.size ~= known.size then
        -- Already replaced by the real book (sent, or downloaded elsewhere).
        return false
    end
    local title = manifestTitle(state, book_id, file)
    NetworkMgr:runWhenConnected(function()
        local message = InfoMessage:new{ text = T(_("Downloading %1…"), title) }
        UIManager:show(message)
        UIManager:forceRePaint()
        local ok, result = self:downloadLibraryBook(book_id, file, title)
        UIManager:close(message)
        if ok then
            open_real(result)
            -- With auto sync on, opening the book reports the inventory already.
            if not self.settings.auto_sync then
                UIManager:scheduleIn(5, function() self:reportInventory(false, false) end)
            end
        else
            UIManager:show(InfoMessage:new{
                text = T(_("Could not download %1.\n\n%2\n\nCheck that Wi-Fi is on and try again."),
                    title, require("CWNGSyncClient").plainReason(result)),
            })
        end
    end)
    return true
end

-- Every way KOReader opens a book (file browser, history, collections, "open
-- last book") goes through ReaderUI:showReader, so this one hook covers them.
function Runtime:installOpenHook()
    shared.plugin = self
    local ok, ReaderUI = pcall(require, "apps/reader/readerui")
    if not ok or ReaderUI._cwngsync_original_showReader then return end
    local original = ReaderUI.showReader
    ReaderUI._cwngsync_original_showReader = original
    ReaderUI.showReader = function(reader_ui, file, ...)
        local n = select("#", ...)
        local args = { ... }
        local plugin = shared.plugin
        if plugin and type(file) == "string" then
            pcall(plugin.finishInterruptedUpdate, plugin)
            local handled_ok, handled = pcall(plugin.openLibraryPlaceholder, plugin, file,
                function(real_file) original(reader_ui, real_file, unpack(args, 1, n)) end)
            if handled_ok and handled then return end
            if not handled_ok then logger.warn("CWNGSync: open hook failed", handled) end
        end
        return original(reader_ui, file, unpack(args, 1, n))
    end
end

-- The library sorts most recent first by modification time; opening a book
-- is what makes it recent. (KOReader's own history only moves the access
-- time, which the device's storage also moves on every read.)
function Runtime:markOpened(file)
    if type(file) ~= "string" or not self:libraryEnabled() then return end
    local folder = file:match("^(.*)/")
    if folder ~= self:getLibraryRoot() and folder ~= self:getBooksFolder() then return end
    local now = os.time()
    pcall(lfs.touch, file, now, now)
    local known_id = nil
    for id, known in pairs(self:getLibraryState().books or {}) do
        if known.path == file then known_id = id break end
    end
    if known_id then
        -- Keep the record in step. Only a cover's time is ever compared with
        -- the file's, so this rides along with the next save instead of
        -- writing every record of the library each time a book is opened.
        local known = self:getLibraryState().books[known_id]
        if known.kind ~= "placeholder" then
            known.mtime = now
        end
    end
end

-- A placeholder opened some way the hook did not see (its record lost): close
-- it and fetch the real book, rather than showing the explanatory page.
function Runtime:rescueOpenedPlaceholder()
    local file = self.ui and self.ui.document and self.ui.document.file
    if not file or not self:isConfigured() then return false end
    local book_id = Runtime.readPlaceholderId(file)
    if not book_id then return false end
    local title = manifestTitle(self:getLibraryState(), book_id, file)
    local ui = self.ui
    UIManager:nextTick(function()
        ui:onClose()
        NetworkMgr:runWhenConnected(function()
            local message = InfoMessage:new{ text = T(_("Downloading %1…"), title) }
            UIManager:show(message)
            UIManager:forceRePaint()
            local ok, result = self:downloadLibraryBook(book_id, file, title)
            UIManager:close(message)
            if ok then
                local ReaderUI = require("apps/reader/readerui")
                local original = ReaderUI._cwngsync_original_showReader or ReaderUI.showReader
                original(ReaderUI, result)
            else
                UIManager:show(InfoMessage:new{
                    text = T(_("Could not download %1.\n\n%2"), title, require("CWNGSyncClient").plainReason(result)),
                })
            end
        end)
    end)
    return true
end

return Runtime
