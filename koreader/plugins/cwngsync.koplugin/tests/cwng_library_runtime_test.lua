-- Behavioural coverage for Runtime:syncLibrary's paging.
--
-- The production runtime is loaded with KOReader's modules stubbed and a fake
-- server whose answers arrive later, the way AsyncHTTP delivers them on a
-- device. What matters is which book list reaches applyLibraryManifest: a list
-- cut short would make every book past the cut look as if it had left the
-- library, and the plan removes those books from the device.

package.path = table.concat({
    "../?.lua",
    "./?.lua",
    package.path,
}, ";")

local function stub(name, value)
    package.loaded[name] = value
end

-- The reader's sidecars, by book path: { data = {...}, custom_cover = bool }.
local sidecars, sidecars_deleted = {}, {}
-- KOReader's own details for a book (custom_metadata.lua), by book path.
local details = {}
local function openDetails(data)
    return {
        readSetting = function(_, key) return data[key] end,
        saveSetting = function(_, key, value) data[key] = value end,
        flushCustomMetadata = function(_, path) details[path] = data return true end,
    }
end
local reader = { instance = nil }

stub("ui/widget/booklist", { resetBookInfoCache = function() end })
stub("datastorage", { getSettingsDir = function() return "/tmp" end, getDataDir = function() return "/tmp" end })
stub("device", { model = "Kindle" })
local function copy(value)
    if type(value) ~= "table" then return value end
    local out = {}
    for k, v in pairs(value) do out[k] = copy(v) end
    return out
end
stub("docsettings", {
    hasSidecarFile = function(_, path) return sidecars[path] ~= nil end,
    findCustomCoverFile = function(_, path) return sidecars[path] and sidecars[path].custom_cover or nil end,
    findCustomMetadataFile = function(_, path) return details[path] and path or nil end,
    openSettingsFile = function(path) return openDetails(path and details[path] or {}) end,
    open = function(_, path)
        local data = {}
        for k, v in pairs((sidecars[path] or {}).data or {}) do data[k] = v end
        data.doc_path = path
        return { data = data, flush = function(self)
            if sidecars.battery_dies then error("no power") end
            sidecars[path] = sidecars[path] or {}
            sidecars[path].data = copy(self.data)
        end }
    end,
    findSidecarFile = function(_, path)
        if sidecars[path] then return path .. ".sdr/metadata.epub.lua", sidecars[path].location or "doc" end
    end,
    updateLocation = function(path, new_path)
        if new_path then details[new_path] = details[path] end
        details[path] = nil
        if new_path == nil then
            sidecars_deleted[path] = true
            sidecars[path] = nil
        else
            sidecars[new_path], sidecars[path] = sidecars[path], nil
        end
    end,
})
stub("apps/reader/readerui", reader)
stub("ui/widget/infomessage", { new = function(_, fields) return fields end })
stub("json", { encode = function(identity)
    local out = {}
    for i = 1, 5 do out[i] = tostring(identity[i]) end
    return table.concat(out, "|")
end, decode = function(body) return { description = body:match('"description": "(.*)"') } end })
stub("ffi/sha2", { md5 = function(text) return "<" .. text .. ">" end })
stub("kobo_sqlite_provider", {})
-- An EPUB here is a file reading "spine: a b c", with those documents in it;
-- "b~new" is document b with other words.
stub("ffi/archiver", { Reader = { new = function()
    local names
    return {
        open = function(_, path)
            local f = io.open(path, "rb")
            names = f and f:read("*a"):match("spine: ([^\n]*)")
            if f then f:close() end
            return names ~= nil
        end,
        iterate = function() return function() end end,
        extractToMemory = function(_, name)
            if name == "META-INF/container.xml" then
                return '<container><rootfile full-path="OEBPS/content.opf"/></container>'
            end
            for document in names:gmatch("%S+") do
                if name == "OEBPS/" .. document:gsub("~.*", "") .. ".xhtml" then return document end
            end
            assert(name == "OEBPS/content.opf", "the package the container names")
            local items, refs = {}, {}
            for document in names:gsub("~%S*", ""):gmatch("%S+") do
                items[#items + 1] = '<item href="' .. document .. '.xhtml" id="' .. document .. '"/>'
                refs[#refs + 1] = '<itemref idref="' .. document .. '"/>'
            end
            return "<package><manifest>" .. table.concat(items) .. "</manifest><spine>"
                .. table.concat(refs) .. "</spine></package>"
        end,
        close = function() end,
    }
end } })
-- KOReader's settings files: each flush keeps a copy of what it wrote, and a
-- restart reads only those copies.
local settings_files = {}
stub("luasettings", { open = function(_, path)
    local file = settings_files[path] or { written = {}, flushes = 0 }
    settings_files[path] = file
    local data = copy(file.written)
    return {
        readSetting = function(_, key) return data[key] end,
        saveSetting = function(_, key, value) data[key] = value end,
        flush = function()
            file.flushes = file.flushes + 1
            file.written = copy(data)
        end,
    }
end })
local network = { up = true }
stub("ui/network/manager", { isConnected = function() return network.up end })
-- KOReader's main loop runs every task that is due before it reads a tap,
-- and a nextTick task is due at once. Only a task scheduled for later lets
-- the loop reach input first (frontend/ui/uimanager.lua, handleInput).
-- `input` counts the blocking requests made between two chances to read one.
local ticks, shown = {}, {}
local input = { since = 0, worst = 0 }
local function blockingRequest()
    input.since = input.since + 1
    if input.since > input.worst then input.worst = input.since end
end
-- The progress notice: what was shown, and whether one is still up.
local notices = { open = 0 }
stub("ui/widget/notification", { new = function(_, fields)
    fields.notice = true
    return fields
end })
stub("ui/uimanager", {
    show = function(_, widget)
        shown[#shown + 1] = widget.text
        if widget.notice then notices.open = notices.open + 1 end
    end,
    close = function(_, widget)
        if widget.notice then notices.open = notices.open - 1 end
    end,
    nextTick = function(_, f) ticks[#ticks + 1] = f end,
    scheduleIn = function(_, seconds, f)
        assert(seconds > 0, "a task due at once does not let input through")
        ticks[#ticks + 1] = function() input.since = 0; f() end
    end,
})
stub("libs/libkoreader-lfs", { attributes = function(path, field)
    local d = io.open(path .. "/.", "rb")
    if d then
        d:close()
        if field then return field == "mode" and "directory" or nil end
        return { mode = "directory" }
    end
    local f = io.open(path, "rb")
    if not f then return nil end
    local size = f:seek("end")
    f:close()
    local attributes = { mode = "file", size = size, modification = 0 }
    if field then return attributes[field] end
    return attributes
end, dir = function(path)
    local names = {}
    local listing = assert(io.popen("ls -a '" .. path .. "'"))
    for name in listing:lines() do names[#names + 1] = name end
    listing:close()
    local i = 0
    return function() i = i + 1; return names[i] end
end })
stub("logger", { warn = function() end, info = function() end, dbg = function() end })
-- Folders are only made for real where a test asks (the other tests use paths
-- like /mnt/us that must look present without existing).
local real_folders = false
stub("util", {
    htmlEntitiesToUtf8 = function(text) return (text:gsub("&#160;", "\194\160"):gsub("&amp;", "&")) end,
    directoryExists = function(path)
        if not real_folders then return true end
        local d = io.open(path .. "/.", "rb")
        if d then d:close() end
        return d ~= nil
    end,
    makePath = function(path) if real_folders then os.execute("mkdir -p '" .. path .. "'") end end,
})
stub("ffi/util", { copyFile = function(from, to)
    local source = assert(io.open(from, "rb"))
    local target = assert(io.open(to, "wb"))
    target:write(source:read("*a"))
    source:close()
    target:close()
end, template = function(text, ...)
    local args = { ... }
    return (text:gsub("%%(%d)", function(n) return tostring(args[tonumber(n)]) end))
end })
stub("gettext", setmetatable({
    ngettext = function(one, many, n) return n == 1 and one or many end,
}, { __call = function(_, text) return text end }))

stub("CWNGSyncClient", { plainReason = function(reason) return tostring(reason) end })
local Runtime = require("cwng_library_runtime")

local function assertEqual(actual, expected, message)
    if actual ~= expected then
        error(string.format("%s\nexpected: %s\nactual: %s",
            message, tostring(expected), tostring(actual)), 2)
    end
end

-- `answer(cursor)` is the server: the body for the page after `cursor`.
-- With `real_apply`, the manifest is applied by the runtime itself, and
-- `fetch(book)` answers each cover download; a table `{ download = f }`
-- instead answers the runtime's own download as the client would,
-- `f(book_id, temp)`.
-- With `blocking`, the list request answers before it returns, as it does on a
-- device without Turbo, and counts as a blocking request.
-- With `automatic`, the sync runs as a wake or network-up sync does, with
-- `real_apply` still applying the list; the limits each request was given are
-- in outcome.list_timeouts and outcome.download_timeouts.
local function sync(answer, real_apply, fetch, root, broken, blocking, automatic)
    local queue, requests = {}, {}
    local outcome = { applied = nil }
    local client = {
        get_library = function(_, _, _, _, _, cursor, ...)
            local count = select("#", ...)
            local callback = select(count, ...)
            -- if_revision, then the page size when the runtime asks for one.
            if count >= 3 then outcome.limit = select(2, ...) end
            if count >= 4 then outcome.list_timeouts = select(3, ...) end
            requests[#requests + 1] = cursor or "first"
            if blocking then
                blockingRequest()
                callback(true, answer(cursor))
            else
                queue[#queue + 1] = function() callback(true, answer(cursor)) end
            end
        end,
    }
    local runtime = setmetatable({
        settings = { username = "reader", password = "secret", show_library_sync = automatic == "shown" },
        device_id = "device",
    }, { __index = Runtime })
    function runtime:libraryEnabled() return true end
    function runtime:getLibraryRoot() return root or "/mnt/us/cwng-library" end
    if real_apply ~= "persist" then
        function runtime:getLibraryState() return { books = {} } end
    end
    function runtime:newSyncClient() return client end
    function runtime:accountOwner() return "reader@server" end
    function runtime:libraryProbe() return {} end
    if real_apply then
        local state = { books = {} }
        outcome.fetched = 0
        if real_apply ~= "persist" then
            function runtime:getLibraryState() return state end
            function runtime:saveLibraryState() end
        end
        function runtime:refreshLibraryViews() if broken == "views" then error("views broke") end end
        function runtime:applyLibraryCollections() end
        function runtime:libraryProbe()
            return { attributes = function() return nil end, isOpen = function() return false end,
                digest = function() return nil end, placeholderId = function() return nil end }
        end
        if type(fetch) == "table" then
            function client:download_file(_, _, _, _, url_path, temp, timeouts)
                blockingRequest()
                outcome.download_timeouts = timeouts
                outcome.fetched = outcome.fetched + 1
                return fetch.download(tonumber(url_path:match("/books/(%d+)/")), temp)
            end
        else
            function runtime:fetchPlaceholder(_, book)
                blockingRequest()
                outcome.fetched = outcome.fetched + 1
                return fetch(book)
            end
        end
        outcome.state = state
        outcome.runtime = runtime
    else
        function runtime:applyLibraryManifest(books, _, _, _, done)
            if broken == "apply" then error("plan broke") end
            outcome.applied = books
            done(true)
        end
    end
    runtime:syncLibrary({
        force = true,
        interactive = (not automatic) and real_apply or nil,
        on_done = function(ok, summary) outcome.ok, outcome.summary = ok, summary end,
    })
    while #queue > 0 or #ticks > 0 do
        if #queue > 0 then table.remove(queue, 1)() else table.remove(ticks, 1)() end
    end
    outcome.requests = requests
    return outcome
end

local function pagesOf(total_pages, per_page)
    return function(cursor)
        local page = (cursor or 0) + 1
        local books = {}
        for i = 1, per_page do
            books[i] = { book_id = (page - 1) * per_page + i }
        end
        return { books = books, next_cursor = page < total_pages and page or nil, revision = "r1" }
    end
end

-- Real files in a scratch folder, so os.remove and os.rename really run.
local folder = os.tmpname()
os.remove(folder)
assert(os.execute("mkdir -p '" .. folder .. "'"))
local placeholders = {}
Runtime.readPlaceholderId = function(path) return placeholders[path] end

local function put(name, placeholder_of)
    local path = folder .. "/" .. name
    local f = assert(io.open(path, "wb"))
    f:write(placeholder_of and "cover" or "the book")
    f:close()
    placeholders[path] = placeholder_of
    return path
end

local function exists(path)
    local f = io.open(path, "rb")
    if f then f:close() end
    return f ~= nil
end

local function newRuntime()
    local runtime = setmetatable({}, { __index = Runtime })
    function runtime:getDocumentContentDigest() return "md5:the book" end
    function runtime:fetchPlaceholder() error("a placeholder was fetched over the book") end
    function runtime:getLibraryState() return { books = {} } end
    return runtime
end

local function testRemovingACoverKeepsTheReadersNotesButNotAStaleStatus()
    local runtime = newRuntime()
    local status_only = put("Status Only [1].epub", 1)
    sidecars[status_only] = { data = { summary = { status = "complete" }, percent_finished = 1 } }
    local noted = put("Noted [2].epub", 2)
    sidecars[noted] = { data = { summary = { status = "reading" }, annotations = { { text = "mine" } },
        last_xpointer = "/body/DocFragment[3]" } }

    assertEqual(runtime:performLibraryAction(nil, { op = "remove_placeholder", book_id = 1, path = status_only }),
        true, "a cover leaving the library is removed")
    assertEqual(sidecars_deleted[status_only], true, "a status only a sync wrote goes with it")

    assertEqual(runtime:performLibraryAction(nil, { op = "remove_placeholder", book_id = 2, path = noted }),
        true, "a cover with notes is removed too")
    assertEqual(exists(noted), false, "the cover file is gone")
    assertEqual(sidecars_deleted[noted], nil, "the reader's notes and position stay")

    -- A retitled book's cover: the notes go to its new name.
    local old_name, new_name = put("Old Title [6].epub", 6), folder .. "/New Title [6].epub"
    sidecars[old_name] = { data = { annotations = { { text = "mine" } } } }
    assertEqual(runtime:performLibraryAction(nil, { op = "remove_placeholder", book_id = 6, path = old_name,
        to = new_name }), true, "a retitled cover is removed")
    assertEqual(sidecars[new_name] and sidecars[new_name].data.annotations[1].text, "mine",
        "its notes are under the new name")
    assertEqual(sidecars[old_name], nil, "and no longer under the old one")

    local taken, occupied = put("Taken [7].epub", 7), folder .. "/Occupied [7].epub"
    sidecars[taken] = { data = { annotations = { { text = "these" } } } }
    sidecars[occupied] = { data = { annotations = { { text = "those" } } } }
    runtime:performLibraryAction(nil, { op = "remove_placeholder", book_id = 7, path = taken, to = occupied })
    assertEqual(sidecars[occupied].data.annotations[1].text, "those", "notes already there are never replaced")
end

local function testAStepDoesNothingToABookChangedSinceThePlan()
    local runtime = newRuntime()
    -- Opened since the plan.
    local open_cover = put("Open Cover [3].epub", 3)
    local open_book = put("Open Book [4].epub")
    reader.instance = { document = { file = open_cover } }
    assertEqual(runtime:performLibraryAction(nil, { op = "remove_placeholder", book_id = 3, path = open_cover }),
        false, "a cover open in the reader is not removed")
    reader.instance = { document = { file = open_book } }
    assertEqual(runtime:performLibraryAction(nil, { op = "remove_download", book_id = 4, path = open_book,
        checksum = "md5:the book" }), false, "a book open in the reader is not removed")
    local moved_to = folder .. "/Renamed [4].epub"
    assertEqual(runtime:performLibraryAction(nil, { op = "move_download", book_id = 4, from = open_book,
        path = moved_to }), false, "nor moved")
    assert(exists(open_cover) and exists(open_book) and not exists(moved_to), "every file is where it was")
    reader.instance = nil

    -- Downloaded over its cover since the plan: it is the book now.
    local became_book = put("Tapped [5].epub")
    assertEqual(runtime:performLibraryAction(nil, { op = "remove_placeholder", book_id = 5, path = became_book }),
        false, "a cover that became the book is not removed")
    assertEqual(runtime:performLibraryAction(nil, { op = "refresh_placeholder", book_id = 5, path = became_book,
        book = { book_id = 5 } }), false, "nor replaced by a new cover")
    assert(exists(became_book), "the downloaded book is still there")
end

local function manyNewBooks(count)
    return function()
        local books = {}
        for id = 1, count do
            books[id] = { book_id = id, filename = "Book [" .. id .. "].epub", rev = "r1", read_status = "unread" }
        end
        return { books = books, revision = "r1" }
    end
end

local function testASyncStopsWhenTheServerStopsAnswering()
    local outcome = sync(manyNewBooks(2000), true, { download = function() return false, nil, nil, "timeout" end })
    assertEqual(outcome.fetched, 3, "three downloads fail in a row, then the sync stops")
    assertEqual(outcome.ok, false, "and says it did not finish")
    assertEqual(shown[#shown]:find("up to date", 1, true), nil, "it never says the library is up to date")
    -- A proxy in front of a server that is down answers for it.
    outcome = sync(manyNewBooks(2000), true, { download = function() return false, nil, nil, "HTTP 502", 502 end })
    assertEqual(outcome.fetched, 3, "a gateway error is the server not answering")
end

local function testBooksTheServerRefusesDoNotStopTheRest()
    -- A book with no format this e-reader opens is refused on every sync. The
    -- server is answering: the books after it must still arrive.
    local root = folder .. "/refused"
    assert(os.execute("mkdir -p '" .. root .. "'"))
    local outcome = sync(manyNewBooks(20), true, { download = function(book_id, temp)
        if book_id <= 5 then return false, nil, nil, "HTTP 404", 404 end
        local f = assert(io.open(temp, "wb"))
        f:write("cover")
        f:close()
        placeholders[temp] = book_id
        return true
    end }, root)
    assertEqual(outcome.fetched, 20, "every book is tried")
    assertEqual(outcome.ok, true, "the sync finishes")
    assertEqual(outcome.state.books["20"] ~= nil, true, "the books after the refused ones arrive")
    assert(shown[#shown]:find("except 5 books", 1, true), "and it says which did not: " .. tostring(shown[#shown]))
end

local function testASyncStopsWhenTheNetworkGoesAway()
    local outcome = sync(manyNewBooks(2000), true, function(book)
        if book.book_id == 10 then network.up = false end
        return true, { size = 1, mtime = 1 }
    end)
    network.up = true
    assertEqual(outcome.fetched, 10, "nothing is attempted after the network went away")
    assertEqual(outcome.ok, false, "and the sync says it did not finish")
    assertEqual(outcome.state.books["10"] ~= nil, true, "what did arrive is recorded")
end

local function testAFewFailedCoversDoNotStopTheRest()
    local outcome = sync(manyNewBooks(50), true, function(book)
        return book.book_id % 10 ~= 0, { size = 1, mtime = 1 }
    end)
    assertEqual(outcome.fetched, 50, "every cover is tried")
    assertEqual(outcome.ok, true, "the sync finishes")
    assert(shown[#shown]:find("except 5 books", 1, true), "and says which did not arrive: " .. tostring(shown[#shown]))
end

local function testBooksThatArrivedDuringTheSyncDoNotStopIt()
    -- Planned as new covers, but by the time their turn comes the books are
    -- there (sent or downloaded meanwhile): skipped, not failures.
    local root = folder .. "/arrived"
    assert(os.execute("mkdir -p '" .. root .. "'"))
    for id = 1, 3 do put("arrived/Book [" .. id .. "].epub") end
    local outcome = sync(manyNewBooks(10), true, function() return true, { size = 1, mtime = 1 } end, root)
    assertEqual(outcome.fetched, 7, "every other cover still arrives")
    assertEqual(outcome.ok, true, "and the sync finishes")
end

local function testTheInventoryKnowsCoversFromBooks()
    local cover = put("Cover [21].epub", 21)
    local book = put("Book [22].epub")
    local swapped = put("Swapped [23].epub")
    local untracked = put("Untracked.epub")
    -- A cover fetched just before KOReader was closed, whose record was never
    -- saved (#2329): still a cover, not a book on the device.
    local orphan = put("Orphan [24].epub", 24)
    local state = { books = {
        ["21"] = { kind = "placeholder", path = cover, size = 5 },       -- "cover" is 5 bytes
        ["22"] = { kind = "downloaded", path = book, size = 8 },
        ["23"] = { kind = "placeholder", path = swapped, size = 5 },     -- replaced: 8 bytes now
    } }
    local runtime = setmetatable({ settings = { library_root = folder } }, { __index = Runtime })
    function runtime:getLibraryState() return state end
    local isPlaceholder = runtime:libraryPlaceholderTest()
    for _, path in ipairs({ cover, book, swapped, untracked }) do
        assertEqual(isPlaceholder(path), runtime:isLibraryPlaceholder(path), "same answer as one by one for " .. path)
    end
    assertEqual(isPlaceholder(cover), true, "a cover is not a book on the device")
    assertEqual(isPlaceholder(swapped), false, "a cover replaced by a file is")
    assertEqual(isPlaceholder(untracked), false, "a book the library never saw is a book")
    assertEqual(isPlaceholder(orphan), true, "a cover whose record was lost is still a cover")
end

local function testTheReaderCanTapBetweenDownloads()
    -- #2329: turning the library on fetched every cover back to back, and
    -- KOReader read no tap until the last one: Android said it was not
    -- responding. Every download must be followed by a chance to read input.
    input.since, input.worst = 0, 0
    local outcome = sync(manyNewBooks(40), true, function() return true, { size = 1, mtime = 1 } end)
    assertEqual(outcome.ok, true, "the sync finishes")
    assertEqual(outcome.fetched, 40, "every cover arrives")
    assertEqual(input.worst, 1, "no two downloads run without KOReader reading input between them")
end

local function testTheReaderCanTapWhileTheListArrives()
    -- #2329: after the covers stopped holding the screen, the list itself
    -- still did. Every page was requested straight after the one before, and
    -- the plan ran straight after the last, so an 800-book library kept
    -- KOReader from reading a tap until all of it had arrived ("Wait / Close").
    input.since, input.worst = 0, 0
    local books, per_page = 0, 50
    local outcome = sync(function(cursor)
        local page = (cursor or 0) + 1
        local list = {}
        for i = 1, per_page do
            books = books + 1
            list[i] = { book_id = books, filename = books .. ".epub", title = "Book " .. books, rev = "1" }
        end
        return { books = list, next_cursor = page < 8 and page or nil, revision = "r1", total = 8 * per_page }
    end, true, function() return true, { size = 1, mtime = 1 } end, nil, nil, true)
    assertEqual(outcome.ok, true, "the sync finishes")
    assertEqual(#outcome.requests, 8, "every page is fetched")
    assertEqual(outcome.fetched, 400, "every cover arrives")
    assertEqual(input.worst, 1, "no two requests, pages or covers, run without KOReader reading input between them")
    assert(type(outcome.limit) == "number" and outcome.limit <= 50,
        "the list is asked for in pages small enough for a cold server disk, got " .. tostring(outcome.limit))
end

-- What the screen showed while a library of 60 books arrived in three pages.
local function noticesOfABigSync(automatic)
    local before = #shown
    notices.open = 0
    local outcome = sync(function(cursor)
        local page = (cursor or 0) + 1
        local list = {}
        for i = 1, 20 do
            local id = (page - 1) * 20 + i
            list[i] = { book_id = id, filename = id .. ".epub", title = "Book " .. id, rev = "1" }
        end
        return { books = list, next_cursor = page < 3 and page or nil, revision = "r1", total = 60 }
    end, true, function() return true, { size = 1, mtime = 1 } end, nil, nil, nil, automatic)
    assertEqual(outcome.ok, true, "the sync finishes")
    assertEqual(outcome.fetched, 60, "every cover arrives")
    assertEqual(notices.open, 0, "no progress notice is left on screen once the sync ends")
    local seen = {}
    for i = before + 1, #shown do seen[shown[i]] = true end
    return seen, #shown - before
end

local function testAFirstFillShowsHowFarItHasGot()
    -- #2329: the only sign of a first fill was a 3-second "Adding N books…".
    local seen = noticesOfABigSync()
    assert(seen["Getting your library list: 20 of 60 books"], "the list's progress is shown")
    assert(seen["Adding 60 books to your library…"], "the fill is announced")
    assert(seen["Adding books to your library: 18 of 60"], "the fill's progress is shown")
    assert(seen["Adding books to your library: 54 of 60"], "and kept up to date")

    -- #2708: nobody asked for an automatic sync, and an e-ink screen flashes
    -- with every notice.
    local _, count = noticesOfABigSync(true)
    assertEqual(count, 0, "an automatic sync shows nothing")
    seen = noticesOfABigSync("shown")
    assert(seen["Getting your library list: 20 of 60 books"] and seen["Adding books to your library: 18 of 60"],
        "unless the reader wants to see it")
end

local function testTheHomeListsCoversAsAFirstFillAddsThem()
    -- #2329: the home read only the list a sync saves when it ends, so it
    -- said "Your books appear here after the first sync" for the whole fill
    -- and filled in at once when the sync stopped.
    local Catalog = require("cwng_catalog")
    local root = "/mnt/us/cwng-library"
    local function listed(runtime)
        local books = runtime:libraryCatalog()
        local count = 0
        for _, entry in ipairs(Catalog.entries(books or {}, runtime:getLibraryState().books, root)) do
            if entry.present then count = count + 1 end
        end
        return count
    end
    local perform = Runtime.performLibraryAction
    local midway
    Runtime.performLibraryAction = function(self, client, action)
        if action.book_id == 40 then midway = listed(self) end
        return perform(self, client, action)
    end
    local ok, err = pcall(function()
        local outcome = sync(manyNewBooks(60), true, function() return true, { size = 1, mtime = 1 } end, root)
        assertEqual(outcome.ok, true, "the sync finishes")
        assertEqual(midway, 39, "the home lists every cover added so far while the fill runs")
        assertEqual(listed(outcome.runtime), 60, "and every book once it ends")
    end)
    Runtime.performLibraryAction = perform
    if not ok then error(err, 0) end
end

local function written(name)
    for path, file in pairs(settings_files) do
        if path:sub(-#name) == name then return file end
    end
end

local function testCoversAlreadyFetchedSurviveKOReaderBeingClosed()
    -- #2329: the records were saved only every half minute, and only once 18
    -- covers were waiting to be shown, so a KOReader closed mid-sync lost
    -- them and fetched every cover again on the next start.
    for path in pairs(settings_files) do settings_files[path] = nil end
    package.loaded["cwng_library_runtime"] = nil
    local fresh = require("cwng_library_runtime")
    local root = folder .. "/interrupted"
    assert(os.execute("mkdir -p '" .. root .. "'"))
    local books = manyNewBooks(100)().books
    local client = { get_library = function(_, _, _, _, _, _, ...)
        local callback = select(select("#", ...), ...)
        ticks[#ticks + 1] = function() callback(true, { books = books, revision = "r1" }) end
    end }
    local runtime = setmetatable({ device_id = "device",
        settings = { server = "http://books", username = "reader", password = "secret" },
    }, { __index = fresh })
    function runtime:libraryEnabled() return true end
    function runtime:getLibraryRoot() return root end
    function runtime:newSyncClient() return client end
    function runtime:refreshLibraryViews() end
    function runtime:applyLibraryCollections() end
    runtime:getLibraryState().owner = runtime:accountOwner()
    local fetched = 0
    function runtime:fetchPlaceholder()
        fetched = fetched + 1
        -- KOReader is closed while the 61st cover downloads.
        if fetched == 61 then fresh._shared.running = "closed" end
        return true, { size = 1, mtime = 1 }
    end
    runtime:syncLibrary({ force = true })
    while #ticks > 0 do table.remove(ticks, 1)() end
    fresh._shared.running = nil
    -- KOReader starts again: a fresh runtime reads only what was written.
    package.loaded["cwng_library_runtime"] = nil
    local restarted = setmetatable({}, { __index = require("cwng_library_runtime") })
    local kept = 0
    for _ in pairs(restarted:getLibraryState().books) do kept = kept + 1 end
    assert(kept >= 50, "at most a few covers are fetched again after a restart, but only "
        .. kept .. " of 61 were saved")
    package.loaded["cwng_library_runtime"] = Runtime
end

-- How many book records the settings files flushed during `action` hold,
-- whichever files the runtime keeps them in.
local function recordsWrittenBy(action)
    local before = {}
    for path, file in pairs(settings_files) do before[path] = file.flushes end
    action()
    local count = 0
    local function walk(value)
        if type(value) ~= "table" then return end
        if value.kind == "placeholder" or value.kind == "downloaded" then count = count + 1 return end
        for _, v in pairs(value) do walk(v) end
    end
    for path, file in pairs(settings_files) do
        if file.flushes ~= (before[path] or 0) then walk(file.written) end
    end
    return count
end

local function restartedLibrary()
    package.loaded["cwng_library_runtime"] = nil
    local restarted = setmetatable({}, { __index = require("cwng_library_runtime") })
    return restarted:getLibraryState()
end

local function testASaveWritesOnlyTheRecordsThatChanged()
    -- #2329: every save serialised and rewrote the record of every book, on
    -- KOReader's main thread: every 10 steps of a sync, at its end, and each
    -- time a book was opened or arrived. At 530 kB on a phone that held the
    -- screen long enough for Android to report KOReader as not responding.
    for path in pairs(settings_files) do settings_files[path] = nil end
    package.loaded["cwng_library_runtime"] = nil
    local fresh = require("cwng_library_runtime")
    local root = folder .. "/big"
    assert(os.execute("mkdir -p '" .. root .. "'"))
    local books = manyNewBooks(1000)().books
    local client = { get_library = function(_, _, _, _, _, _, ...)
        local callback = select(select("#", ...), ...)
        ticks[#ticks + 1] = function() callback(true, { books = books, revision = "r1" }) end
    end }
    local runtime = setmetatable({ device_id = "device",
        settings = { server = "http://books", username = "reader", password = "secret" },
    }, { __index = fresh })
    function runtime:libraryEnabled() return true end
    function runtime:getLibraryRoot() return root end
    function runtime:newSyncClient() return client end
    function runtime:refreshLibraryViews() end
    function runtime:applyLibraryCollections() end
    function runtime:fetchPlaceholder() return true, { size = 1, mtime = 1 } end
    runtime:getLibraryState().owner = runtime:accountOwner()
    local outcome = {}
    runtime:syncLibrary({ force = true, on_done = function(ok) outcome.ok = ok end })
    while #ticks > 0 do table.remove(ticks, 1)() end
    assertEqual(outcome.ok, true, "the sync of 1000 books finishes")

    local state = runtime:getLibraryState()
    state.books["500"].status = "reading" -- one book opened
    local count = recordsWrittenBy(function() runtime:saveLibraryState() end)
    assert(count >= 1, "the changed record is written")
    assert(count <= 100, "a save after one book changed writes " .. count .. " of 1000 records")
    assertEqual(recordsWrittenBy(function() runtime:saveLibraryState() end), 0,
        "a save with nothing changed writes no records")

    state.books["7"] = nil -- a book left the library
    runtime:saveLibraryState()
    local after = restartedLibrary()
    local kept = 0
    for _ in pairs(after.books) do kept = kept + 1 end
    assertEqual(kept, 999, "a restart reads every record back")
    assertEqual(after.books["7"], nil, "without the one removed")
    assertEqual(after.books["500"].status, "reading", "and with the change")
    assertEqual(after.books["1000"].kind, "placeholder", "including the last book")
    assertEqual(after.revision, "r1", "and the revision")
    package.loaded["cwng_library_runtime"] = Runtime
end

local function testRecordsSavedByAnEarlierVersionAreKept()
    -- The records used to sit inside cwngsync_library.lua itself. A device
    -- updating the plugin keeps them, and they move out on the first save.
    for path in pairs(settings_files) do settings_files[path] = nil end
    local older = { version = 1, revision = "r1", owner = "http://books|reader", books = {
        ["1"] = { kind = "placeholder", path = "/x/Cover [1].epub", rev = "a", status = "unread" },
        ["2"] = { kind = "downloaded", path = "/x/Book [2].epub", rev = "b", checksum = "md5:b" },
    } }
    settings_files["/tmp/cwngsync_library.lua"] = { written = { state = older }, flushes = 0 }
    local state = restartedLibrary()
    assertEqual(state.books["1"].kind, "placeholder", "the earlier cover is known")
    assertEqual(state.books["2"].checksum, "md5:b", "and the earlier download")
    package.loaded["cwng_library_runtime"].saveLibraryState(setmetatable({}, { __index = package.loaded["cwng_library_runtime"] }))
    state = restartedLibrary()
    assertEqual(state.books["1"] ~= nil and state.books["2"] ~= nil, true, "both are still there after a save and a restart")
    assertEqual(state.owner, "http://books|reader", "with the account they belong to")
    package.loaded["cwng_library_runtime"] = Runtime
end

local function testTheBookListIsWrittenOncePerSyncNotWithEveryRecord()
    local outcome = sync(manyNewBooks(60), "persist", function() return true, { size = 1, mtime = 1 } end)
    assertEqual(outcome.ok, true, "the sync finishes")
    for _ = 1, 5 do outcome.runtime:saveLibraryState() end -- five books opened
    local list, records = written("cwngsync_library_list.lua"), written("cwngsync_library.lua")
    assertEqual(list.flushes, 1, "the book list is written once")
    assertEqual(#list.written.manifest, 60, "with every book")
    assertEqual(records.written.state.manifest, nil, "the records are written without it")
    assertEqual(outcome.runtime:getLibraryState().manifest ~= nil, true, "and it stays in memory")

    -- KOReader restarts: a fresh runtime reads only what was written.
    package.loaded["cwng_library_runtime"] = nil
    local restarted = setmetatable({}, { __index = require("cwng_library_runtime") })
    local state = restarted:getLibraryState()
    assertEqual(#state.manifest, 60, "the book list comes back")
    assertEqual(state.books["60"] ~= nil, true, "with the records")

    -- A list from another revision than the records is not trusted.
    list.written.revision = "some other revision"
    package.loaded["cwng_library_runtime"] = nil
    restarted = setmetatable({}, { __index = require("cwng_library_runtime") })
    assertEqual(restarted:getLibraryState().manifest, nil, "a list that does not match the records is ignored")
    package.loaded["cwng_library_runtime"] = Runtime
end

local function testALibraryWhoseListWasNotSavedIsNotEmptied()
    -- KOReader's settings write fails without a word (a full disk), so the
    -- records can reach the disk while the book list does not. After a
    -- restart the server's "nothing changed" must not be applied to a list
    -- the device no longer has: that would remove every cover and download.
    for path in pairs(settings_files) do settings_files[path] = nil end
    local root = folder .. "/unsaved"
    assert(os.execute("mkdir -p '" .. root .. "'"))
    local cover, book = put("unsaved/Cover [1].epub", 1), put("unsaved/Book [2].epub")
    local list = {
        { book_id = 1, filename = "Cover [1].epub", rev = "a", read_status = "unread" },
        { book_id = 2, filename = "Book [2].epub", rev = "b", read_status = "unread", checksum = "md5:book" },
    }
    local asked = {}
    local client = { get_library = function(_, _, _, _, _, _, if_revision, ...)
        local callback = select(select("#", ...), ...)
        asked[#asked + 1] = if_revision or "everything"
        ticks[#ticks + 1] = function()
            callback(true, if_revision == "r1" and { unchanged = true, revision = "r1" }
                or { books = list, revision = "r1" })
        end
    end }
    local function start()
        package.loaded["cwng_library_runtime"] = nil
        local restarted = require("cwng_library_runtime")
        restarted.readPlaceholderId = Runtime.readPlaceholderId
        local runtime = setmetatable({ device_id = "device",
            settings = { server = "http://books", username = "reader", password = "secret" },
        }, { __index = restarted })
        function runtime:libraryEnabled() return true end
        function runtime:getLibraryRoot() return root end
        function runtime:newSyncClient() return client end
        function runtime:refreshLibraryViews() end
        function runtime:applyLibraryCollections() end
        function runtime:getDocumentContentDigest(path) return path == book and "md5:book" or nil end
        return runtime
    end
    local function run(runtime, opts)
        local outcome = {}
        opts.on_done = function(ok) outcome.ok = ok end
        runtime:syncLibrary(opts)
        while #ticks > 0 do table.remove(ticks, 1)() end
        return outcome
    end

    local runtime = start()
    local state = runtime:getLibraryState()
    state.owner = runtime:accountOwner()
    state.books["1"] = { kind = "placeholder", path = cover, size = 5, mtime = 0, rev = "a", status = "unread" }
    state.books["2"] = { kind = "downloaded", path = book, checksum = "md5:book", rev = "b", status = "unread" }
    assertEqual(run(runtime, { force = true }).ok, true, "the first sync finishes")
    written("cwngsync_library_list.lua").written = {} -- the list never reached the disk

    asked = {}
    local outcome = run(start(), {})
    assertEqual(outcome.ok, true, "the sync after the restart finishes")
    assertEqual(exists(cover), true, "the cover is still there")
    assertEqual(exists(book), true, "and so is the downloaded book")
    assertEqual(asked[1], "everything", "the device asks for the whole list")
    assertEqual(#(written("cwngsync_library_list.lua").written.manifest or {}), 2, "and saves it again")
    package.loaded["cwng_library_runtime"] = Runtime
end

local function testAnErrorInASyncDoesNotStopLaterSyncs()
    local outcome = sync(pagesOf(1, 1), false, nil, nil, "apply")
    assertEqual(outcome.ok, false, "an error while reading the list ends the sync")
    assertEqual(sync(pagesOf(1, 1)).ok, true, "and the next sync runs")

    outcome = sync(manyNewBooks(40), true, function() return true, { size = 1, mtime = 1 } end, nil, "views")
    assertEqual(outcome.ok, false, "an error in a step ends the sync")
    assertEqual(sync(pagesOf(1, 1)).ok, true, "and the next sync runs")
end

local function testEveryPageOfABigLibraryReachesTheDevice()
    -- 250 pages is 50,000 books at the server's page size of 200.
    local outcome = sync(pagesOf(250, 2))
    assertEqual(outcome.ok, true, "a long library must sync")
    assertEqual(#outcome.applied, 500, "every book of every page must be applied")
    assertEqual(outcome.applied[500].book_id, 500, "the last page must be there")
end

local function testAListThatDoesNotFinishIsNotApplied()
    -- Past the runtime's guard of 5000 pages; bounded only so that a runtime
    -- without the guard fails here instead of looping forever.
    local outcome = sync(pagesOf(6000, 1))
    assertEqual(outcome.applied, nil, "a list cut short must never be applied")
    assertEqual(outcome.ok, false, "the sync must fail")
    assert(type(outcome.summary) == "string" and outcome.summary ~= "", "the failure must say why")
    -- The failed sync let go: the next one runs.
    local again = sync(pagesOf(1, 1))
    assertEqual(again.ok, true, "a later sync must run after a failed one")
end

local function testAServerRepeatingItsCursorStopsAtOnce()
    local outcome = sync(function()
        return { books = { { book_id = 1 } }, next_cursor = "same", revision = "r1" }
    end)
    assertEqual(outcome.applied, nil, "a list that does not advance must never be applied")
    assertEqual(outcome.ok, false, "the sync must fail")
    assertEqual(#outcome.requests, 2, "the repeat must stop the sync, not run it to the page limit")
end

local function testNothingChangedIsNotAnAnswerToAWholeListRequest()
    local outcome = sync(function() return { unchanged = true, revision = "r1" } end)
    assertEqual(outcome.applied, nil, "an empty list must never be applied")
    assertEqual(outcome.ok, false, "the sync must fail")
end

local function testTheSameAccountTypedAnotherWayKeepsItsLibrary()
    -- Retyping the server with a slash at the end, or the name with a
    -- capital, is not a new account: its downloads must not be handed over.
    local function owner(server, username)
        return setmetatable({ settings = { server = server, username = username } },
            { __index = Runtime }):accountOwner()
    end
    local state = { owner = owner("http://books.example.org:8083", "reader"), books = { ["1"] = { path = "/b.epub" } } }
    local Library = require("cwng_library")
    local probe = { attributes = function() return { mode = "file" } end }
    assertEqual(Library.handover(state, owner("http://books.example.org:8083/", "Reader"), probe), nil,
        "the same account must keep its library")
    assertEqual(state.books["1"] ~= nil, true, "and its books")
    assertEqual(owner("http://books.example.org:8083", "other") ~= state.owner, true, "another reader is another account")
end

local function testAnotherAccountsBooksLeaveTheLibraryFolder()
    -- A device moved to another account (a parent's Kindle handed to a
    -- child's account) must not show the first account's books on the new
    -- home, and their names, which carry the other server's ids, must not
    -- block the new account's. They stay on the device with their notes.
    real_folders = true
    local root = folder .. "/handover"
    local aside = root .. " - ann"
    os.execute("mkdir -p '" .. root .. "' '" .. aside .. "'")
    local function file(path, text)
        local f = assert(io.open(path, "wb"))
        f:write(text or "the book")
        f:close()
        return path
    end
    local kept = file(root .. "/Kept [3].epub")
    local sent = file(root .. "/Sent [9].epub")
    local cover = file(root .. "/Cover [5].epub", "cover")
    placeholders[cover] = 5
    -- A cover an interrupted sync left behind, unknown to the library.
    local stray = file(root .. "/Stray [7].epub", "cover")
    placeholders[stray] = 7
    local reading = file(root .. "/Open [4].epub")
    reader.instance = { document = { file = reading } }
    local earlier = file(aside .. "/Sent [9].epub", "set aside before")
    file(aside .. "/.cwng-account", "http://old.example:8083|ann")
    sidecars[kept] = { data = { percent_finished = 0.4 } }
    local state = { owner = "http://old.example:8083|ann", books = {
        ["3"] = { kind = "download", path = kept },
        ["5"] = { kind = "placeholder", path = cover, size = #"cover" },
    } }
    local queue = {}
    local client = { get_library = function(_, _, _, _, _, _, ...)
        local callback = select(select("#", ...), ...)
        queue[#queue + 1] = function() callback(true, { books = {}, revision = "r1" }) end
    end }
    local runtime = setmetatable({ settings = { username = "kid", password = "secret" }, device_id = "device" },
        { __index = Runtime })
    function runtime:libraryEnabled() return true end
    function runtime:getLibraryRoot() return root end
    function runtime:getLibraryState() return state end
    function runtime:saveLibraryState() end
    function runtime:accountOwner() return "https://new.example|kid" end
    function runtime:newSyncClient() return client end
    function runtime:refreshLibraryViews() end
    function runtime:applyLibraryCollections() end
    function runtime:libraryProbe()
        return { attributes = function(path)
                local a = io.open(path, "rb")
                if not a then return nil end
                local size = a:seek("end")
                a:close()
                return { size = size, modification = 0 }
            end, isOpen = function() return false end, digest = function() return nil end,
            placeholderId = Runtime.readPlaceholderId }
    end
    shown = {}
    runtime:syncLibrary({ force = true, on_done = function() end })
    while #queue > 0 or #ticks > 0 do
        if #queue > 0 then table.remove(queue, 1)() else table.remove(ticks, 1)() end
    end
    real_folders = false
    reader.instance = nil
    local function present(path)
        local f = io.open(path, "rb")
        if f then f:close() end
        return f ~= nil
    end
    assertEqual(present(kept) or present(sent), false, "the previous account's books must leave the library folder")
    assertEqual(present(aside .. "/Kept [3].epub"), true, "a downloaded book must stay on the device")
    assertEqual(sidecars[aside .. "/Kept [3].epub"] ~= nil, true, "with its position and notes")
    assertEqual(present(aside .. "/Sent [9] (2).epub"), true, "a book sent to the device must stay too, beside a namesake")
    local f = io.open(earlier, "rb")
    assertEqual(f:read("*a"), "set aside before", "a book set aside earlier must not be overwritten")
    f:close()
    assertEqual(present(reading), true, "the book open on screen must stay where KOReader will save it")
    assertEqual(present(cover), false, "the previous account's covers must go")
    assertEqual(present(aside .. "/Cover [5].epub"), false, "and not be carried along")
    assertEqual(present(aside .. "/Stray [7].epub"), false,
        "a stray cover must not be set aside: opening it there would fetch the new server's book 7")
    local told = false
    for _, text in ipairs(shown) do
        if type(text) == "string" and text:find("handover - ann", 1, true) then told = true end
    end
    assertEqual(told, true, "the reader must be told where the books went")
end

local function testBooksComeBackWithTheirAccount()
    -- Connected to the wrong account by mistake and back again: the books of
    -- the right one return to the home with their notes, including the ones
    -- sent to the device, which no sync would bring back.
    real_folders = true
    local root = folder .. "/return"
    local mine = root .. " - ann (2)"
    local namesake = root .. " - ann"
    os.execute("mkdir -p '" .. root .. "' '" .. mine .. "' '" .. namesake .. "'")
    local function file(path, text)
        local f = assert(io.open(path, "wb"))
        f:write(text or "the book")
        f:close()
        return path
    end
    local function read(path)
        local f = io.open(path, "rb")
        if not f then return nil end
        local text = f:read("*a")
        f:close()
        return text
    end
    -- An "ann" on another server set her books aside here first.
    file(namesake .. "/.cwng-account", "https://other.example|ann")
    file(namesake .. "/Other [3].epub", "the other server's book 3")
    file(mine .. "/.cwng-account", "http://old.example:8083|ann")
    file(mine .. "/Kept [3].epub", "ann's book 3")
    file(mine .. "/Sent [9].epub", "sent to ann")
    sidecars[mine .. "/Kept [3].epub"] = { data = { percent_finished = 0.4 } }
    local kids = file(root .. "/Kid [1].epub", "kid's book")
    local state = { owner = "https://new.example|kid", books = {} }
    local queue = {}
    local client = { get_library = function(_, _, _, _, _, _, ...)
        local callback = select(select("#", ...), ...)
        queue[#queue + 1] = function() callback(true, { books = {}, revision = "r1" }) end
    end }
    local runtime = setmetatable({ settings = { username = "ann", password = "secret" }, device_id = "device" },
        { __index = Runtime })
    function runtime:libraryEnabled() return true end
    function runtime:getLibraryRoot() return root end
    function runtime:getLibraryState() return state end
    function runtime:saveLibraryState() end
    function runtime:accountOwner() return "http://old.example:8083|ann" end
    function runtime:newSyncClient() return client end
    function runtime:refreshLibraryViews() end
    function runtime:applyLibraryCollections() end
    function runtime:libraryProbe()
        return { attributes = function(path) return read(path) and { size = #read(path), modification = 0 } end,
            isOpen = function() return false end, digest = function() return nil end,
            placeholderId = Runtime.readPlaceholderId }
    end
    shown = {}
    runtime:syncLibrary({ force = true, on_done = function() end })
    while #queue > 0 or #ticks > 0 do
        if #queue > 0 then table.remove(queue, 1)() else table.remove(ticks, 1)() end
    end
    assertEqual(read(root .. "/Kept [3].epub"), "ann's book 3", "her downloaded book must be back in the library")
    assertEqual(sidecars[root .. "/Kept [3].epub"] ~= nil, true, "with its position and notes")
    assertEqual(read(root .. "/Sent [9].epub"), "sent to ann", "and the book sent to her device")
    assertEqual(read(root .. "/Other [3].epub"), nil,
        "a namesake's books must stay away: their names carry another server's ids")
    assertEqual(read(namesake .. "/Other [3].epub"), "the other server's book 3", "and stay where they were")
    assertEqual(read(mine .. "/.cwng-account"), nil, "her emptied folder must go")
    assertEqual(read(kids), nil, "the account she left must not stay on her home")
    local kid_folder = root .. " - kid"
    assertEqual(read(kid_folder .. "/Kid [1].epub"), "kid's book", "its books wait in a folder of their own")
    assertEqual(read(kid_folder .. "/.cwng-account"), "https://new.example|kid", "marked as that account's")
    local told = false
    for _, text in ipairs(shown) do
        if type(text) == "string" and text:find("are back in the library", 1, true) then told = true end
    end
    assertEqual(told, true, "the reader must be told the books are back")

    -- A book that cannot come back, because the name is taken, keeps its
    -- folder, so it is not lost.
    local busy = file(root .. "/Busy [5].epub", "the current account's book 5")
    os.execute("mkdir -p '" .. mine .. "'")
    file(mine .. "/.cwng-account", "http://old.example:8083|ann")
    file(mine .. "/Busy [5].epub", "ann's book 5")
    local returned = runtime:bringBackBooksOf("http://old.example:8083|ann", client)
    real_folders = false
    assertEqual(#returned, 0, "nothing may overwrite a book of the library")
    assertEqual(read(busy), "the current account's book 5", "the library's book is untouched")
    assertEqual(read(mine .. "/Busy [5].epub"), "ann's book 5", "and hers stays set aside")
    assertEqual(read(mine .. "/.cwng-account"), "http://old.example:8083|ann", "in a folder still marked hers")
end

-- #2329, 2026-10-24: on a weak network each page of the list held KOReader's
-- screen for up to the 30 seconds a request was allowed, and an automatic
-- sync pushed on through every page: Android showed "not responding" at
-- "200 of 1350 books". Nobody is waiting on an automatic sync, so it may give
-- up sooner; Sync now is asked for and keeps the long limits.
local function testAnAutomaticSyncHoldsTheScreenForLessThanSyncNow()
    local automatic = sync(pagesOf(2, 1), nil, nil, nil, nil, nil, true)
    assertEqual(automatic.ok, true, "an automatic sync on a good network finishes")
    local runtime = setmetatable({ settings = { username = "reader", password = "secret" },
        device_id = "device" }, { __index = Runtime })
    local seen
    function runtime:libraryEnabled() return true end
    function runtime:getLibraryRoot() return "/mnt/us/cwng-library" end
    function runtime:getLibraryState() return { books = {} } end
    function runtime:accountOwner() return "reader@server" end
    function runtime:libraryProbe() return {} end
    function runtime:applyLibraryManifest(_, _, _, _, done) done(true) end
    function runtime:newSyncClient()
        return { get_library = function(_, _, _, _, _, _, ...)
            local count = select("#", ...)
            if count >= 4 then seen = select(3, ...) end
            select(count, ...)(true, { books = {}, revision = "r1" })
        end }
    end
    runtime:syncLibrary({ force = true, interactive = true })
    while #ticks > 0 do table.remove(ticks, 1)() end
    assert(seen == nil or (seen[2] or 0) >= 30, "Sync now keeps its long limit")
    -- The first fill after connecting is watched as closely as Sync now.
    seen = "not asked"
    runtime:syncLibrary({ force = true, after_setup = true })
    while #ticks > 0 do table.remove(ticks, 1)() end
    assert(seen == nil or (type(seen) == "table" and (seen[2] or 0) >= 30), "the first fill keeps the long limit")
    assert(type(automatic.list_timeouts) == "table", "an automatic sync must say how long a page may take")
    local total = automatic.list_timeouts[2]
    assert(total and total <= 8, "an automatic page may hold the screen at most a few seconds, not "
        .. tostring(total))
    assert(seen == nil or (seen[2] or 0) >= 30, "Sync now keeps its long limit")
end

local function testAFailedAutomaticSyncWaitsBeforeTryingAgain()
    -- The file browser opening, a wake and the network coming up each start
    -- an automatic sync. After one failed, the next must not freeze the
    -- screen again a moment later: it waits the usual interval.
    package.loaded["cwng_library_runtime"] = nil
    local fresh = require("cwng_library_runtime")
    local requests = 0
    local runtime = setmetatable({ settings = { username = "reader", password = "secret" },
        device_id = "device" }, { __index = fresh })
    function runtime:libraryEnabled() return true end
    function runtime:getLibraryRoot() return "/mnt/us/cwng-library" end
    function runtime:getLibraryState() return { books = {} } end
    function runtime:accountOwner() return "reader@server" end
    function runtime:libraryProbe() return {} end
    function runtime:applyLibraryManifest(_, _, _, _, done) done(true) end
    function runtime:newSyncClient()
        return { get_library = function(_, _, _, _, _, _, ...)
            requests = requests + 1
            select(select("#", ...), ...)(false, nil, "the server took too long to answer")
        end }
    end
    local outcomes = {}
    local function run(opts)
        opts.on_done = function(ok) outcomes[#outcomes + 1] = ok end
        runtime:syncLibrary(opts)
        while #ticks > 0 do table.remove(ticks, 1)() end
    end
    run({})
    assertEqual(requests, 1, "the automatic sync asks for the list")
    assertEqual(outcomes[1], false, "and fails")
    run({})
    assertEqual(requests, 1, "the next automatic sync waits rather than freezing the screen again")
    run({ force = true, interactive = true })
    assertEqual(requests, 2, "Sync now still runs at once")
    package.loaded["cwng_library_runtime"] = Runtime
end

local function testAnAutomaticSyncStopsAtTheFirstCoverThatDoesNotArrive()
    local outcome = sync(manyNewBooks(2000), true, { download = function() return false, nil, nil, "timeout" end },
        nil, nil, nil, true)
    assertEqual(outcome.ok, false, "the automatic sync does not finish")
    assertEqual(outcome.fetched, 1, "it stops at the first cover the server does not send")
    assert(type(outcome.download_timeouts) == "table" and (outcome.download_timeouts[2] or 99) <= 8,
        "and waits only a few seconds for it")
    -- Sync now keeps trying a little longer, as before.
    outcome = sync(manyNewBooks(2000), true, { download = function() return false, nil, nil, "timeout" end })
    assertEqual(outcome.fetched, 3, "Sync now gives three covers a chance")
end

-- #2522: a device whose reader keeps downloaded books in a folder of their own.
-- Every file is real, and the server's book N holds "book N".
local function deviceWithBooksFolder()
    real_folders = true
    local home = os.tmpname()
    os.remove(home)
    local device = { home = home, library = home .. "/.library", books = home .. "/Books",
        settings = { username = "ann", password = "secret" }, online = {} }
    os.execute("mkdir -p '" .. device.library .. "' '" .. device.books .. "'")
    G_reader_settings = { -- luacheck: ignore
        readSetting = function(_, key) return device.online[key] end,
        saveSetting = function(_, key, value) device.online[key] = value end,
        flush = function() end,
    }
    device.online.home_dir = device.library
    local function write(path, text)
        local f = assert(io.open(path, "wb"))
        f:write(text)
        f:close()
    end
    function device.read(path)
        local f = io.open(path, "rb")
        local text = f and f:read("*a")
        if f then f:close() end
        return text
    end
    device.write = write
    local readPlaceholderId = Runtime.readPlaceholderId
    Runtime.readPlaceholderId = function(path)
        return tonumber((device.read(path) or ""):match("^cover (%d+)"))
    end
    function device.name(id) return "Title " .. id .. " [" .. id .. "].epub" end
    local client = { download_file = function(_, _, _, _, _, url, temp)
        local id, what = url:match("/books/(%d+)/(%w+)$")
        write(temp, (what == "file" and "book " or "cover ") .. id)
        return true, nil, nil
    end }
    local state = { books = {}, manifest = {}, revision = "r1" }
    local runtime = setmetatable({ settings = device.settings, settings_key = "cwngsync", device_id = "device" }, { __index = Runtime })
    function runtime:getLibraryRoot() return device.library end
    function runtime:getLibraryState() return state end
    function runtime:saveLibraryState() end
    function runtime:newSyncClient() return client end
    function runtime:refreshLibraryViews() end
    function runtime:applyLibraryCollections() end
    function runtime:getDocumentContentDigest(path) return device.read(path) end
    function runtime:startCopyAtSavedPlace(path) device.placed = path end
    device.runtime, device.state = runtime, state
    function device.run()
        while #ticks > 0 do table.remove(ticks, 1)() end
    end
    function device.sync(ids)
        local books = {}
        for i, id in ipairs(ids) do
            books[i] = { book_id = id, filename = device.name(id), checksum = "book " .. id, rev = "r",
                read_status = "unread" }
        end
        local token = {}
        Runtime._shared.running = token
        runtime:applyLibraryManifest(books, "r1", token, {}, function() Runtime._shared.running = nil end)
        device.run()
    end
    -- What is in each folder, as "id:what" in order of id.
    function device.holds(folder)
        local out = {}
        for id = 1, 9 do
            local text = device.read(folder .. "/" .. device.name(id))
            if text then out[#out + 1] = id .. ":" .. text:match("^%w+") end
        end
        return table.concat(out, " ")
    end
    function device.move(folder)
        local moved, left
        local started, reason = runtime:setBooksFolder(folder, function(m, l) moved, left = m, l end)
        device.run()
        return started and moved .. " moved, " .. left .. " left" or reason
    end
    function device.close()
        Runtime.readPlaceholderId = readPlaceholderId
        real_folders = false
        G_reader_settings = nil -- luacheck: ignore
        os.execute("rm -rf '" .. home .. "'")
    end
    return device
end

local function testDownloadedBooksLiveInTheFolderTheReaderChose()
    local d = deviceWithBooksFolder()
    d.sync({ 1, 2, 3, 4 })
    local function cover(id) return d.library .. "/" .. d.name(id) end
    local function book(id) return d.books .. "/" .. d.name(id) end
    assertEqual(select(2, d.runtime:downloadLibraryBook(1, cover(1))), cover(1),
        "without a folder of their own, books replace their covers")
    sidecars[cover(1)] = { data = { percent_finished = 0.4, annotations = {} } }
    d.write(cover(8), "book 8, sent from the website")
    d.write(d.books .. "/My own.epub", "mine")

    assertEqual(d.move(d.books), "2 moved, 0 left", "books on the device move to the chosen folder")
    assertEqual(d.holds(d.books), "1:book 8:book", "both of them")
    assertEqual(d.holds(d.library), "2:cover 3:cover 4:cover", "and only covers stay behind")
    assertEqual(sidecars[book(1)] and sidecars[book(1)].data.percent_finished, 0.4, "with their highlights and place")
    assertEqual(d.online.home_dir, d.books, "KOReader's own browser opens on the books")

    sidecars[cover(2)] = { data = { percent_finished = 0.7, annotations = {} } }
    local _, opened = d.runtime:downloadLibraryBook(2, cover(2))
    assertEqual(opened, book(2), "a book opened from its cover is downloaded there")
    assertEqual(d.placed, book(2), "and starts at the place saved for it")
    assertEqual(sidecars[book(2)] and sidecars[book(2)].data.percent_finished, 0.7, "and takes over the place its cover kept")

    d.write(book(3), "book 3")
    d.runtime:noteDelivered({ path = book(3), checksum = "book 3" })
    d.write(book(4), "something of the reader's")
    local _, beside = d.runtime:downloadLibraryBook(4, cover(4))
    assertEqual(d.read(beside), "book 4", "a book whose name is taken is kept beside the reader's file")
    assertEqual(d.read(book(4)), "something of the reader's", "which is not overwritten")
    assertEqual(d.holds(d.library), "", "a book that arrived needs no cover")

    d.sync({ 1, 2, 3, 4 })
    assertEqual(d.holds(d.library), "", "the next sync finds every book in place")
    os.remove(book(1))
    d.sync({ 1, 2, 4 })
    assertEqual(d.holds(d.library), "1:cover", "a book deleted on the device is a cover again")
    assertEqual(d.read(book(3)), nil, "and one that left the shelves goes")

    -- Back to one folder, as if the two were on different storage.
    local rename = os.rename
    os.rename = function(from, to) -- luacheck: ignore
        if from:match("^(.*)/") ~= to:match("^(.*)/") then return nil, "Invalid cross-device link" end
        return rename(from, to)
    end
    local result = d.move(d.library)
    os.rename = rename -- luacheck: ignore
    assertEqual(result, "3 moved, 1 left", "choosing the library folder again brings the library's books back")
    assertEqual(d.read(cover(4)), "book 4", "under their own names")
    assertEqual(d.read(book(4)), "something of the reader's", "a file whose name is taken stays")
    assertEqual(d.read(d.books .. "/My own.epub"), "mine", "and leaves the reader's own")
    assertEqual(d.read(cover(2)), "book 2", "whole")
    assertEqual(d.settings.books_folder, nil, "with the normal folder in use")
    d.close()
end

local function testAMissingFolderLosesNoBook()
    local d = deviceWithBooksFolder()
    d.sync({ 1, 2 })
    d.move(d.books)
    d.runtime:downloadLibraryBook(1, d.library .. "/" .. d.name(1))
    os.execute("mv '" .. d.books .. "' '" .. d.home .. "/card'")
    local ok = d.runtime:downloadLibraryBook(2, d.library .. "/" .. d.name(2))
    assertEqual(ok, false, "nothing is downloaded while the memory card is out")
    d.sync({ 1, 2 })
    assertEqual(d.holds(d.library), "2:cover", "and its books are not taken for deleted ones")
    os.execute("mv '" .. d.home .. "/card' '" .. d.books .. "'")
    d.sync({ 1, 2 })
    assertEqual(d.holds(d.books) .. " / " .. d.holds(d.library), "1:book / 2:cover", "they are there when it returns")

    os.execute("mv '" .. d.books .. "' '" .. d.home .. "/card'")
    d.sync({ 2 })
    os.execute("mv '" .. d.home .. "/card' '" .. d.books .. "'")
    d.sync({ 2 })
    assertEqual(d.holds(d.books), "", "a book that left the shelves meanwhile goes once the card is back")
    d.close()
end

local function testTheFolderCanBeChosenBeforeTheFirstSync()
    local d = deviceWithBooksFolder()
    d.state.manifest, d.state.revision = nil, nil
    assertEqual(d.move(d.books), "0 moved, 0 left", "with nothing on the device yet")
    assertEqual(d.state.revision, nil, "and no list is taken for received")
    d.sync({ 1 })
    assertEqual(d.holds(d.library), "1:cover", "the first sync still fills the library")
    assertEqual(d.move("/proc/nowhere"), "KOReader cannot write to that folder", "a folder that cannot be used is refused")
    assertEqual(d.settings.books_folder, d.books, "and the old one kept")
    d.close()
end

-- #3232: the library's description goes beside a downloaded book whose file
-- has none, where KOReader's own file browser reads it.
local function testABookWithoutADescriptionGetsTheLibrarys()
    local d = deviceWithBooksFolder()
    local function path(id) return d.library .. "/" .. d.name(id) end
    local function shown(id) return details[path(id)] and details[path(id)].custom_props.description end
    local in_file, asked, answers = {}, 0, true
    stub("document/documentregistry", {
        hasProvider = function() return true end,
        openDocument = function(_, file)
            return {
                loadDocument = function(_, full) return full == false end,
                getProps = function() return { title = "Title", description = in_file[d.read(file)] } end,
                close = function() end,
            }
        end,
    })
    local client = d.runtime:newSyncClient()
    local download = client.download_file
    local library = "Of the sea"
    client.download_file = function(self, user, password, model, device, url, temp)
        if not url:match("/description$") then return download(self, user, password, model, device, url, temp) end
        asked = asked + 1
        if not answers then return false, nil, nil, "HTTP 404", 404 end
        d.write(temp, '{"description": "' .. library .. '"}')
        return true
    end

    d.sync({ 1, 2, 3, 4, 5 })
    d.runtime:downloadLibraryBook(1, path(1))
    assertEqual(shown(1), "Of the sea", "a book without a description shows the library's")
    assertEqual(d.read(path(1)), "book 1", "and its file is the library's, unchanged")
    assertEqual(details[path(1)].doc_props.title, "Title", "KOReader keeps what the file itself says")

    in_file["book 2"] = "From the publisher"
    d.runtime:downloadLibraryBook(2, path(2))
    assertEqual(shown(2), nil, "a file with a description of its own keeps it")
    assertEqual(asked, 1, "and the server is not asked for one")

    details[path(3)] = { custom_props = { description = "My own words" }, doc_props = {} }
    d.runtime:downloadLibraryBook(3, path(3))
    assertEqual(shown(3), "My own words", "what the reader wrote is not replaced")

    answers = false
    assertEqual(d.runtime:downloadLibraryBook(4, path(4)), true, "a server without descriptions still gives the book")
    assertEqual(shown(4), nil, "which then has none")

    -- Downloaded again after the description changed in the library.
    answers, library = true, "Of the deep sea"
    d.runtime:downloadLibraryBook(1, path(1))
    assertEqual(shown(1), "Of the deep sea", "the library's newer text replaces its older one")
    d.write(path(5), "book 5")
    d.runtime:noteDelivered({ path = path(5), checksum = "book 5" })
    assertEqual(shown(5), "Of the deep sea", "a book sent from the website gets it too")

    -- Back to covers, and then out of the library.
    for id = 1, 3 do os.remove(path(id)) end
    details[path(2)] = { custom_props = { description = "x", title = "My title" }, cwng_description = "x" }
    d.sync({ 1, 2, 3 })
    d.sync({})
    assertEqual(shown(1), nil, "the description a sync wrote goes with the book")
    assertEqual(shown(2), "x", "but not with details the reader changed")
    assertEqual(shown(3), "My own words", "and the reader's own stays")
    d.close()
    details = {}
end

-- The device changes account: the earlier one's books leave both folders, and
-- those on a memory card that is out leave once it is back.
local function testAnotherAccountsBooksLeaveBothFolders()
    local d = deviceWithBooksFolder()
    d.sync({ 1, 2 })
    d.move(d.books)
    d.runtime:downloadLibraryBook(1, d.library .. "/" .. d.name(1))
    d.write(d.library .. "/" .. d.name(5), "book 5, could not move")
    d.write(d.books .. "/My own.epub", "mine")
    local client = d.runtime:newSyncClient()
    local aside = d.runtime:setAsideBooksOf("http://s|ann", client)
    assertEqual(d.holds(aside), "1:book 5:book", "her books wait together")
    assertEqual(d.holds(d.books) .. "/" .. d.holds(d.library), "/2:cover", "and none stays with the next account")
    assertEqual(d.read(d.books .. "/My own.epub"), "mine", "the reader's own book is nobody's")
    assertEqual(#d.runtime:bringBackBooksOf("http://s|ann", client), 2, "they return with her")

    os.execute("mv '" .. d.books .. "' '" .. d.home .. "/card'")
    d.runtime:setAsideBooksOf("http://s|ann", client)
    d.runtime:setAsideBooksOf("http://s|bob", client)
    d.state.owner = "http://s|kid"
    assertEqual(d.runtime:setAsideReturnedBooks(client), nil, "nothing to move while the card is out")
    os.execute("mv '" .. d.home .. "/card' '" .. d.books .. "'")
    local late = d.runtime:setAsideReturnedBooks(client)
    assertEqual(d.holds(d.books), "", "back in, the card shows the kid none of her books")
    assertEqual(d.holds(late), "1:book 5:book", "which are set aside")
    assertEqual(late:match(" %- (%w+)$"), "ann", "as hers: bob never had the card")
    assertEqual(d.read(d.books .. "/My own.epub"), "mine", "the reader's own book stays")
    d.write(d.books .. "/" .. d.name(3), "book 3")
    assertEqual(d.runtime:setAsideReturnedBooks(client), nil, "and the kid's later books are left alone")

    -- A book that cannot move (it is open) stays its owner's until it can.
    local perform, stuck = d.runtime.performLibraryAction, true
    d.runtime.performLibraryAction = function(this, c, step)
        if stuck and step.from == d.books .. "/" .. d.name(3) then return false end
        return perform(this, c, step)
    end
    d.runtime:setAsideBooksOf("http://s|kid", client)
    d.state.owner = "http://s|bob"
    d.write(d.books .. "/" .. d.name(4), "book 4")
    d.write(d.library .. "/" .. d.name(6), "book 6, could not move")
    d.runtime:setAsideReturnedBooks(client)
    assertEqual(d.runtime:leftBooksIn(d.books).names[d.name(3)], "http://s|kid", "still known as the kid's")
    stuck = false
    local kids = d.runtime:setAsideReturnedBooks(client)
    assertEqual(d.holds(kids), "3:book", "set aside once it can move")
    assertEqual(kids:match(" %- (%w+)$"), "kid", "as the kid's")
    assertEqual(d.holds(d.books) .. "/" .. d.holds(d.library), "4:book/2:cover 6:book", "bob keeps his own")
    assertEqual(d.runtime:leftBooksIn(d.books), nil, "and nothing is waiting any more")
    d.close()
end

-- #2571: a downloaded book whose title, tags or cover changed on the website.
-- `first` and `second` are the server's file before and after the change.
local function deviceWithAChangedBook(first, second, sidecar)
    local d = deviceWithBooksFolder()
    local downloads, served = 0, { [1] = first, [2] = "spine: x" }
    local client = { download_file = function(_, _, _, _, _, url, temp, timeouts)
        local id = tonumber(url:match("/books/(%d+)/file$"))
        if id then downloads = downloads + 1 end
        d.timeouts = timeouts
        d.write(temp, id and (d.damaged or served[id]) or "cover " .. url:match("/books/(%d+)/"))
        return true, nil, id and served[id] or nil
    end }
    d.serve = function(id, text) served[id] = text end
    d.waiting = {}
    function d.runtime:newSyncClient() return client end
    function d.runtime:getDocumentDigest(path) return d.read(path) end
    function d.runtime:readPending() return d.waiting end
    function d.runtime:wasReadHere(path)
        return ((sidecars[path] or {}).data or {}).last_xpointer ~= nil
    end
    function d.update(ids, opts)
        local books, before = {}, downloads
        for i, id in ipairs(ids) do
            books[i] = { book_id = id, filename = d.name(id), checksum = served[id] or "spine: n",
                size = (opts or {}).size or 100, rev = "r", read_status = "unread" }
        end
        local token = {}
        Runtime._shared.running = token
        d.runtime:applyLibraryManifest(books, "r2", token, opts or {}, function() Runtime._shared.running = nil end)
        d.run()
        return downloads - before
    end
    d.update({ 1 })
    d.path = d.library .. "/" .. d.name(1)
    assertEqual(select(2, d.runtime:downloadLibraryBook(1, d.path)), d.path, "the book is downloaded")
    assertEqual(d.update({ 1 }), 0, "and stays as it is while the server's file does")
    sidecars[d.path] = sidecar
    d.serve(1, second)
    d.close_folders = d.close
    function d.close() sidecars = {}; reader.instance = nil; d.close_folders() end
    return d
end

local function placeAndNotes(data)
    local out = { tostring(data.last_xpointer) }
    for _, item in ipairs(data.annotations or {}) do
        out[#out + 1] = table.concat({ item.page, item.pos0 or "-", item.pos1 or "-" }, " ")
    end
    return table.concat(out, "\n")
end

local function testAChangedBookIsBroughtUpToDateWhereItIs()
    local d = deviceWithAChangedBook("spine: a b", "spine: a b\nnew title", { data = {
        last_xpointer = "/body/DocFragment[2]/body/p[3].0",
        doc_props = { title = "old title" },
        annotations = {
            { text = "words", datetime = "monday", page = "/body/DocFragment[2]/body/p[1].0",
                pos0 = "/body/DocFragment[2]/body/p[1].0", pos1 = "/body/DocFragment[2]/body/p[1].5" },
        },
    } })
    local before = placeAndNotes(sidecars[d.path].data)
    assertEqual(d.update({ 1 }), 1, "the new file is downloaded")
    assertEqual(d.read(d.path), "spine: a b\nnew title", "over the old one")
    assertEqual(d.read(d.path .. ".cwngsync.part"), nil, "leaving nothing behind")
    local data = sidecars[d.path].data
    assertEqual(placeAndNotes(data), before, "the place and highlight are where they were")
    assertEqual(data.doc_props, nil, "the old title is forgotten")
    assertEqual(data.annotations[1].cwng_native_id, "koreader-<spine: a b|monday|/body/DocFragment[2]/body/p[1].0"
        .. "|/body/DocFragment[2]/body/p[1].0|/body/DocFragment[2]/body/p[1].5>",
        "the highlight keeps the id the server knows it by")
    assertEqual(d.update({ 1 }), 0, "once")
    d.close()
end

local function testACoverPageAddedInFrontMovesThePlaceAlong()
    local d = deviceWithAChangedBook("spine: a b", "spine: titlepage a b", { data = {
        last_xpointer = "/body/DocFragment[2]/body/p[3].0",
        annotations = {
            { text = "words", page = "/body/DocFragment[1]/body/p[1].0",
                pos0 = "/body/DocFragment[1]/body/p[1].0", pos1 = "/body/DocFragment[2]/body/DocFragment[7].5" },
            { page = "/body/DocFragment[2]/body" },
        },
    } })
    d.update({ 1 })
    assertEqual(placeAndNotes(sidecars[d.path].data), "/body/DocFragment[3]/body/p[3].0\n"
        .. "/body/DocFragment[2]/body/p[1].0 /body/DocFragment[2]/body/p[1].0 /body/DocFragment[3]/body/DocFragment[7].5\n"
        .. "/body/DocFragment[3]/body - -", "everything counts one document higher")
    d.serve(1, "spine: a b")
    d.update({ 1 })
    assertEqual(sidecars[d.path].data.last_xpointer, "/body/DocFragment[2]/body/p[3].0", "and back without it")
    d.close()
end

local function testABookWhoseContentsChangedKeepsTheCopyThatWasRead()
    local place = { last_xpointer = "/body/DocFragment[2]/body/p[3].0" }
    for why, case in pairs({
        ["other contents"] = { "spine: a b c", "spine: a c b", { data = place } },
        ["the same documents with other words"] = { "spine: a b", "spine: a b~new", { data = place } },
        ["a highlight on the cover page"] = { "spine: t a b", "spine: t~new a b",
            { data = { annotations = { { text = "w", page = "/body/DocFragment[1]/body/p[1].0" } } } } },
        ["more than a cover page gone"] = { "spine: x y a", "spine: z a", { data = place } },
        ["not an EPUB"] = { "pages", "other pages", { data = place } },
        ["unread, but marked"] = { "spine: a b c", "spine: d e f", { data = { annotations = { { text = "w" } } } } },
        ["marked in the older format"] = { "spine: a b", "spine: t a b",
            { data = { last_xpointer = place.last_xpointer, highlight = { { {} } } } } },
        ["sidecar filed under the file's digest"] = { "spine: a", "spine: a\nnew", { data = place, location = "hash" } },
    }) do
        local d = deviceWithAChangedBook(case[1], case[2], case[3])
        d.update({ 1 })
        assertEqual(d.read(d.path), case[1], why .. ": the copy stays")
        assertEqual(d.update({ 1 }), 0, why .. ": and is not downloaded at every sync")
        assertEqual(d.read(d.path .. ".cwngsync.part"), nil, why .. ": nothing is left behind")
        d.close()
    end
    local d = deviceWithAChangedBook("pages", "other pages", nil)
    d.update({ 1 })
    assertEqual(d.read(d.path), "other pages", "a copy nobody opened has nothing to lose")
    d.close()
end

local function testABookIsNotReplacedUnderTheReader()
    local d = deviceWithAChangedBook("spine: a", "spine: a\nnew", nil)
    reader.instance = { document = { file = d.path } }
    assertEqual(d.update({ 1 }), 0, "not while it is open")
    reader.instance = nil
    d.waiting = { ["spine: a"] = { progress = "p" } }
    assertEqual(d.update({ 1 }), 0, "nor before its place was sent")
    d.waiting = {}
    d.damaged = "spine: half"
    d.update({ 1 })
    assertEqual(d.read(d.path), "spine: a", "nor by a damaged download")
    d.damaged = nil
    assertEqual(d.update({ 1 }), 1, "it is tried again")
    assertEqual(d.read(d.path), "spine: a\nnew", "and arrives")
    d.write(d.path, "changed on the device")
    d.serve(1, "spine: a\nnewer")
    assertEqual(d.update({ 1 }), 0, "a file changed on the device is the reader's")
    d.close()
end

local function testAnAutomaticSyncUpdatesAFewBooksAtATime()
    local d = deviceWithAChangedBook("spine: a", "spine: a", nil)
    local ids = { 1, 2, 3, 4, 5 }
    for _, id in ipairs(ids) do d.serve(id, "spine: a") end
    d.update(ids)
    for _, id in ipairs(ids) do d.runtime:downloadLibraryBook(id, d.library .. "/" .. d.name(id)) end
    for _, id in ipairs(ids) do d.serve(id, "spine: a\nnew") end
    local automatic = { automatic = true }
    reader.instance = { document = { file = "/another book.epub" } }
    assertEqual(d.update(ids, automatic), 0, "none while someone reads")
    reader.instance = nil
    assertEqual(d.update(ids, { automatic = true, size = 50 * 1024 * 1024 }), 0, "no big ones")
    assertEqual(d.update(ids, automatic), 3, "a few")
    assertEqual(d.timeouts ~= nil, true, "each with a time limit")
    assertEqual(d.update(ids, automatic), 2, "then the rest")
    for _, id in ipairs(ids) do d.serve(id, "spine: a\nnewer") end
    assertEqual(d.update(ids, { interactive = true, size = 50 * 1024 * 1024 }), 5, "Sync now does them all")
    d.close()
end

-- calibre writes every document anew when it changes a book's details.
local function testTheSameTextWrittenAnotherWayIsTheSame()
    local BookUpdate, util = require("cwng_book_update"), require("util")
    local function outline(text) return BookUpdate.outline(text, util.htmlEntitiesToUtf8) end
    local before = outline('<html><head><title>1</title></head><body class="x">\n<p>caf&eacute;&#160;&amp; <a id="n"/>one<br/></p></body></html>')
    assertEqual(outline("<?xml version='1.0'?>\n<html lang='en'>\n <head><meta/></head>\n <body class='x'>\n\n"
        .. "<p>café\194\160&amp; <a id='n'></a>one<br></br></p></body></html>\n"), before, "another header, quotes and entities")
    for _, other in ipairs({ "<p>café\194\160&amp; one<br/></p>", "<p>café\194\160&amp; <a/>two<br/></p>" }) do
        assertEqual(outline("<body>\n" .. other .. "</body></html>") ~= before, true, "an element or a word less is not")
    end
end

testTheSameTextWrittenAnotherWayIsTheSame()
-- The file is the new one, and KOReader stopped before the place was moved.
local function testAnUpdateCutShortIsFinishedBeforeTheBookIsOpened()
    for _, open_already in ipairs({ false, true }) do
        local place = { last_xpointer = "/body/DocFragment[2]/body/p[3].0" }
        local d = deviceWithAChangedBook("spine: a b", "spine: t a b", { data = place })
        sidecars.battery_dies = true
        d.update({ 1 })
        sidecars.battery_dies = nil
        assertEqual(d.read(d.path), "spine: t a b", "the new file is there")
        assertEqual(sidecars[d.path].data.last_xpointer, place.last_xpointer, "with the old place")
        Runtime._shared.update = nil
        local opened = open_already and { doc_path = d.path, last_xpointer = place.last_xpointer }
        d.runtime.ui = opened and { document = { file = d.path }, doc_settings = { data = opened } } or {}
        for _ = 1, 2 do assertEqual(d.runtime:finishInterruptedUpdate(), true, "it is finished") end
        assertEqual(sidecars[d.path].data.last_xpointer, "/body/DocFragment[3]/body/p[3].0", "once")
        if opened then
            assertEqual(opened.last_xpointer, "/body/DocFragment[3]/body/p[3].0", "also in the book being opened")
        end
        assertEqual(d.update({ 1 }), 0, "and nothing is downloaded again")
        d.close()
    end
end

testAnUpdateCutShortIsFinishedBeforeTheBookIsOpened()
testAChangedBookIsBroughtUpToDateWhereItIs()
testACoverPageAddedInFrontMovesThePlaceAlong()
testABookWhoseContentsChangedKeepsTheCopyThatWasRead()
testABookIsNotReplacedUnderTheReader()
testAnAutomaticSyncUpdatesAFewBooksAtATime()

-- #2530: the reader selects covers in KOReader's file browser and downloads
-- them in one go from the select-mode menu.
local function selectionOf(paths)
    local closed = {}
    local fm = { selected_files = {}, plus_dialog = closed }
    for path, selected in pairs(paths) do fm.selected_files[path] = selected end
    function fm:onToggleSelectMode() self.selected_files = nil end
    return fm
end

local function testSelectedCoversDownloadInOneGo()
    local d = deviceWithBooksFolder()
    d.settings.server, d.settings.library_enabled = "http://s", true
    package.loaded["ui/network/manager"].runWhenConnected = function(_, f) f() end
    function d.runtime:reportInventory() d.reported = true end
    d.sync({ 1, 2, 3, 4 })
    local function cover(id) return d.library .. "/" .. d.name(id) end
    d.write(d.books .. "/My own.epub", "mine")

    local fm = selectionOf({ [cover(1)] = true, [cover(3)] = true, [cover(2)] = false,
        [d.books .. "/My own.epub"] = true })
    local row = d.runtime:selectionDownloadRow(fm)
    assertEqual(row and row[1].text, "Download 2 books", "the menu offers the selected cloud books, and only those")
    local before, redraws = #shown, {}
    function d.runtime:refreshLibraryViews(paths) redraws[#redraws + 1] = #paths end
    row[1].callback()
    d.run()
    assertEqual(table.concat(redraws, ","), "2", "the library is redrawn once, with both books")
    assertEqual(d.holds(d.library), "1:book 2:cover 3:book 4:cover", "both arrive, nothing else does")
    assertEqual(fm.selected_files, nil, "select mode ends")
    assertEqual(shown[#shown], "Downloaded 2 books.", "the reader is told when they are all here")
    assertEqual(#shown - before > 2, true, "with progress on the way")
    assertEqual(d.reported, true, "and the server learns what is on the device")
    assertEqual(d.runtime:selectionDownloadRow(selectionOf({ [cover(1)] = true })), nil,
        "a book already here is not offered again")

    -- One book the server refuses does not stop the others.
    local client = d.runtime:newSyncClient()
    local download = client.download_file
    client.download_file = function(c, u, p, m, id, url, temp)
        if url:match("/books/2/file$") then return false, nil, nil, "HTTP 404" end
        return download(c, u, p, m, id, url, temp)
    end
    d.runtime:downloadLibraryBooks(d.runtime:libraryPlaceholdersIn({ cover(2), cover(4) }))
    d.run()
    assertEqual(d.holds(d.library), "1:book 2:cover 3:book 4:book", "the next book still comes")
    assertEqual(shown[#shown]:match("^Downloaded 1 of 2 books") ~= nil and shown[#shown]:match("Title 2") ~= nil, true,
        "and the reader is told which one did not")
    client.download_file = download
    d.close()
end

local function testBulkDownloadStopsWhenTheServerIsGone()
    local d = deviceWithBooksFolder()
    d.settings.server, d.settings.library_enabled = "http://s", true
    package.loaded["ui/network/manager"].runWhenConnected = function(_, f) f() end
    function d.runtime:reportInventory() d.reported = true end
    d.sync({ 1, 2, 3, 4, 5, 6 })
    local client = d.runtime:newSyncClient()
    local download, tries = client.download_file, 0
    client.download_file = function() tries = tries + 1 return false, nil, nil, "timeout" end
    local paths = {}
    for id = 1, 6 do paths[id] = d.library .. "/" .. d.name(id) end
    local result
    d.runtime:downloadLibraryBooks(d.runtime:libraryPlaceholdersIn(paths),
        function(downloaded, failed, not_tried) result = downloaded .. "/" .. #failed .. "/" .. not_tried end)
    d.run()
    assertEqual(tries, 3, "three failures in a row stop it")
    assertEqual(result, "0/3/3", "and the rest are not tried")
    assertEqual(shown[#shown]:match("Stopped with 3 books left") ~= nil, true, "the reader is told why it stopped")
    assertEqual(d.reported, nil, "nothing new to report")
    client.download_file = download
    d.close()
end

-- The row goes on top of KOReader's own select-mode menu, once however many
-- reader instances install the hook.
local function testTheSelectMenuOffersTheDownload()
    local d = deviceWithBooksFolder()
    d.settings.server, d.settings.library_enabled = "http://s", true
    d.sync({ 1, 2 })
    local FileManager = {}
    function FileManager:getPlusDialogButtons() return "title", { { { text = "Delete" } } } end
    package.loaded["apps/filemanager/filemanager"] = FileManager
    d.runtime:installSelectionHook()
    d.runtime:installSelectionHook()
    local cover = d.library .. "/" .. d.name(1)
    local _, buttons = FileManager.getPlusDialogButtons(selectionOf({ [cover] = true }))
    assertEqual(buttons[1][1].text .. "|" .. #buttons[2] .. "|" .. buttons[3][1].text,
        "Download 1 book|0|Delete", "on top, once, above KOReader's own buttons")
    _, buttons = FileManager.getPlusDialogButtons(selectionOf({ [d.books .. "/x.epub"] = true }))
    assertEqual(buttons[1][1].text, "Delete", "and not at all without a cloud book selected")
    local fm = { selected_files = nil }
    _, buttons = FileManager.getPlusDialogButtons(fm)
    assertEqual(#buttons, 1, "nor outside select mode")
    package.loaded["apps/filemanager/filemanager"] = nil
    d.close()
end


-- A book sent from the website while the downloads run is not fetched again.
local function testABookThatArrivesMeanwhileIsNotDownloadedAgain()
    local d = deviceWithBooksFolder()
    d.settings.server, d.settings.library_enabled = "http://s", true
    package.loaded["ui/network/manager"].runWhenConnected = function(_, f) f() end
    function d.runtime:reportInventory() end
    d.sync({ 1, 2, 3 })
    local function cover(id) return d.library .. "/" .. d.name(id) end
    local client = d.runtime:newSyncClient()
    local download, fetched = client.download_file, {}
    client.download_file = function(c, u, p, m, id, url, temp)
        local book = url:match("/books/(%d+)/file$")
        fetched[#fetched + 1] = book
        if book == "1" then d.write(cover(2), "book 2, sent from the website") end
        return download(c, u, p, m, id, url, temp)
    end
    d.runtime:downloadLibraryBooks(d.runtime:libraryPlaceholdersIn({ cover(1), cover(2), cover(3) }))
    d.run()
    assertEqual(table.concat(fetched, ","), "1,3", "only the books still missing are fetched")
    assertEqual(d.read(cover(2)), "book 2, sent from the website", "the one that arrived is left as it is")
    client.download_file = download
    d.close()
end

testSelectedCoversDownloadInOneGo()
testABookThatArrivesMeanwhileIsNotDownloadedAgain()
testBulkDownloadStopsWhenTheServerIsGone()
testTheSelectMenuOffersTheDownload()
testABookWithoutADescriptionGetsTheLibrarys()
testAnotherAccountsBooksLeaveBothFolders()
testTheFolderCanBeChosenBeforeTheFirstSync()
testDownloadedBooksLiveInTheFolderTheReaderChose()
testAMissingFolderLosesNoBook()
testEveryPageOfABigLibraryReachesTheDevice()
testAnotherAccountsBooksLeaveTheLibraryFolder()
testBooksComeBackWithTheirAccount()
testAListThatDoesNotFinishIsNotApplied()
testTheSameAccountTypedAnotherWayKeepsItsLibrary()
testNothingChangedIsNotAnAnswerToAWholeListRequest()
testAServerRepeatingItsCursorStopsAtOnce()
testRemovingACoverKeepsTheReadersNotesButNotAStaleStatus()
testAStepDoesNothingToABookChangedSinceThePlan()
testASyncStopsWhenTheServerStopsAnswering()
testBooksTheServerRefusesDoNotStopTheRest()
testASyncStopsWhenTheNetworkGoesAway()
testAFewFailedCoversDoNotStopTheRest()
testBooksThatArrivedDuringTheSyncDoNotStopIt()
testTheInventoryKnowsCoversFromBooks()
testTheReaderCanTapBetweenDownloads()
testTheReaderCanTapWhileTheListArrives()
testAFirstFillShowsHowFarItHasGot()
testTheHomeListsCoversAsAFirstFillAddsThem()
testCoversAlreadyFetchedSurviveKOReaderBeingClosed()
testTheBookListIsWrittenOncePerSyncNotWithEveryRecord()
testASaveWritesOnlyTheRecordsThatChanged()
testRecordsSavedByAnEarlierVersionAreKept()
testALibraryWhoseListWasNotSavedIsNotEmptied()
testAnErrorInASyncDoesNotStopLaterSyncs()
testAnAutomaticSyncHoldsTheScreenForLessThanSyncNow()
testAFailedAutomaticSyncWaitsBeforeTryingAgain()
testAnAutomaticSyncStopsAtTheFirstCoverThatDoesNotArrive()
os.execute("rm -rf '" .. folder .. "'")

print("cwng_library_runtime tests passed")
