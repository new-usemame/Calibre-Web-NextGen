-- Load the whole plugin and use its menu callbacks, settings and digest method.
package.path = '../?.lua;./?.lua;' .. package.path
local function stub()
    return setmetatable({}, { __index = function() return stub() end,
        __call = function() return stub() end })
end
local data, hashed, file_reads, flushed = {}, {}, 0, 0
local scheduled, online, ticks = {}, false, {}
local function nextTick()
    local due = ticks
    ticks = {}
    for _, task in ipairs(due) do task() end
end
local ui_manager = {
    show = function() end,
    scheduleIn = function(_, _, task) scheduled[task] = true end,
    nextTick = function(_, task) ticks[#ticks + 1] = task end,
    unschedule = function(_, task) if task then scheduled[task] = nil end end,
}
local real_md5 = os.getenv('CWNG_REAL_MD5') == '1' and require('ffi/sha2').md5 or nil
local function nameDigest(value) return real_md5 and real_md5(value) or ('hash<' .. value .. '>') end
local reader_settings = {
    readSetting = function(_, key, default) return data[key] or default end,
    saveSetting = function(_, key, value) data[key] = value end,
    flush = function() flushed = flushed + 1 end,
    delSetting = function(_, key) data[key] = nil end,
}
local env
env = setmetatable({
    G_reader_settings = reader_settings,
    require = function(name)
        if name == 'ui/widget/container/widgetcontainer' then
            return { extend = function(_, value) return value end }
        elseif name == 'gettext' then return function(value) return value end
        elseif name == 'ffi/sha2' then return { md5 = function(value)
            hashed[#hashed + 1] = value
            return nameDigest(value)
        end }
        elseif name == 'cwng_setup' or name == 'sync_logic' or name == 'cwng_pending'
                or name == 'cwng_library' then return require(name)
        elseif name == 'cwng_l10n' then return assert(loadfile('../cwng_l10n.lua', 't', env))()
        elseif name == 'cwng_auto_sync' then return assert(loadfile('../cwng_auto_sync.lua', 't', env))()
        elseif name == 'cwng_library_runtime' then return assert(loadfile('../cwng_library_runtime.lua', 't', env))()
        elseif name == 'ui/network/manager' then return { isConnected = function() return online end }
        elseif name == 'ui/uimanager' then return ui_manager
        elseif name == 'optmath' then return { roundPercent = function(value) return value end }
        elseif name == 'libs/libkoreader-lfs' then return { attributes = function() return { size = 4096, modification = 1700000000 } end }
        elseif name == 'util' then return { partialMD5 = function(path)
            file_reads = file_reads + 1
            return 'binary<' .. path .. '>'
        end }
        elseif name == 'CWNGSyncClient' then
            return { new = function() return { authorize = function() return true, {} end } end }
        elseif name == 'device_annotations' then return { getProvider = function() return nil end }
        elseif name == 'device_identity' then return { settle = function() end }
        elseif name == 'ffi/util' then return { template = function(value) return value end }
        end
        return stub()
    end,
}, { __index = _G })
local plugin = assert(loadfile('../main.lua', 't', env))()
local function instance(settings, path)
    return setmetatable({ settings_key = 'cwngsync', settings = settings or {},
        cancelSleepScreenSync = function() end,
        ui = { document = { file = path or '/books/Title - Author.epub' } },
        push_timestamp = 100, pull_timestamp = 100,
    }, { __index = plugin })
end
local function find(items, text)
    for _, item in ipairs(items) do
        if item.text == text then return item end
        local child = find(item.sub_item_table or {}, text)
        if child then return child end
    end
end
local p = instance()
assert(p:getDocumentDigest() == 'binary</books/Title - Author.epub>', 'old settings must retain binary matching')
local menu = assert(find(p:getAdvancedMenuItems(), 'Document matching method'), 'matching setting must be reachable from Advanced')
local binary = assert(find(menu.sub_item_table, 'Binary: match file contents'))
local filename = assert(find(menu.sub_item_table, 'Filename: match exact names'))
assert(binary.checked_func() and not filename.checked_func(), 'existing settings select binary')
filename.callback()
assert(filename.checked_func() and not binary.checked_func(), 'filename radio choice updates')
assert(data.cwngsync.document_matching == 'filename' and flushed == 1, 'choice is saved and flushed')
assert(p.push_timestamp == 0 and p.pull_timestamp == 0, 'old identity debounce does not suppress new sync')
local reads_before = file_reads
assert(p:getDocumentDigest() == nameDigest('Title - Author.epub'), 'current document uses basename including extension')
assert(p:getDocumentDigest('/other/Title - Author.epub') == nameDigest('Title - Author.epub'), 'explicit library path uses same exact identity')
assert(p:getDocumentDigest('/mnt/École - الكاتب.EPUB') == nameDigest('École - الكاتب.EPUB'), 'UTF-8 and extension case are preserved')
assert(file_reads == reads_before, 'filename matching must not read or rehash the file bytes')
assert(instance(data.cwngsync):getDocumentDigest() == nameDigest('Title - Author.epub'), 'choice survives a new plugin instance')
assert(p:getDocumentDigest('') == nil and p:getDocumentDigest('/directory/') == nil, 'empty names never create an identity')
p.ui.document = nil
assert(p:getDocumentDigest() == nil, 'no open document remains a safe no-op')
binary.callback()
assert(binary.checked_func() and not filename.checked_func(), 'binary can be restored')
assert(data.cwngsync.document_matching == 'binary' and flushed == 2, 'restored choice persists')
assert(p:getDocumentDigest('/other/book.epub') == 'binary</other/book.epub>', 'binary algorithm is unchanged')
assert(instance({ document_matching = 'future-value' }):getDocumentDigest() == 'binary</books/Title - Author.epub>', 'unknown stored values preserve binary fallback')
print('document matching menu/digest/persistence tests passed')

-- Capture through the real auto-sync mixin, preserving offline identities when
-- the user changes the method. Existing captures must not be renamed in place.
local q = instance({ server = 'http://library', username = 'reader' })
q.isConfigured = function() return true end
q.accountOwner = function() return 'http://library|reader' end
q.ui.document.info = { has_pages = false }
q.ui.rolling = { getLastProgress = function() return '/body/p[7]' end,
    getLastPercent = function() return 0.37 end }
q:queueOpenBook(false, nil, true)
local old_id = 'binary</books/Title - Author.epub>'
local captured = assert(q:readPending()[old_id])
assert(captured.percentage == 0.37 and captured.progress == '/body/p[7]', 'real capture records reader position')
q:setDocumentMatching('filename')
assert(q:readPending()[old_id] == captured and captured.document == old_id,
    'changing method cannot rewrite an offline capture identity')
q:queueOpenBook(false, nil, true)
local name_id = nameDigest('Title - Author.epub')
assert(q:readPending()[old_id] == captured, 'new captures preserve old offline work')
assert(q:readPending()[name_id].document == name_id and q:readPending()[name_id].percentage == 0.37,
    'future automatic captures use filename identity and the real reader position')
assert(captured.content_digest == nil, 'binary captures need no extra digest')
local waiting = q:readPending()[name_id]
assert(waiting.content_digest == old_id, 'filename capture retains the bytes at observation time')
local queue = { [name_id] = waiting }
require('cwng_pending').record(queue, {document=name_id, owner=waiting.owner, status='complete'})
assert(queue[name_id].content_digest == old_id, 'status merge preserves the page digest')
print('document matching automatic/offline capture tests passed')

-- The rolling view can report the same page number after moving its locator.
-- Keep observing in manual mode so a later Sync now captures the reading time.
local timed = instance({ auto_sync = false, pages_before_update = 1 })
local evening = 1790000000
local pos, clock = '/body/p[6]', evening
env.os = setmetatable({ time = function() return clock end }, { __index = os })
timed.isConfigured = function() return true end
timed.ui.document.info = { has_pages = false }
timed.ui.rolling = { getLastProgress = function() return pos end, getLastPercent = function() return 0.37 end }
timed.schedulePeriodicPush = function() error('manual mode must not schedule an automatic push') end
timed.last_page = 41
timed:recordOpenedPosition()
timed:registerEvents()
assert(timed.onPageUpdate, 'manual mode still observes positions')
-- KOReader sends the event first and updates its position after it.
local function moveTo(locator, at, event)
    clock = at
    timed[event](timed, 42)
    pos = locator
    nextTick()
end
moveTo('/body/p[7]', evening + 10, 'onPageUpdate')
clock = evening + 20
assert(timed:captureOpenBook(false).captured_at == evening + 10, 'a page is dated when it was turned to, not at Sync now')
moveTo('/body/p[7]', evening + 30, 'onPageUpdate')
assert(timed:captureOpenBook(false).captured_at == evening + 10, 'redrawing the same spot does not advance reading time')
moveTo('/body/p[8]', evening + 50, 'onPageUpdate')
clock = evening + 60
assert(timed:captureOpenBook(false).captured_at == evening + 50, 'a new rolling locator gets its own time on the same page')
moveTo('/body/p[9]', evening + 70, 'onPosUpdate')
clock = evening + 80
assert(timed:captureOpenBook(false).captured_at == evening + 70, 'scrolling is dated too')

-- While a finger drags the text, KOReader keeps reporting the old position. It
-- updates it on release, without another event.
do
    local function checkAgain()
        local due = scheduled
        scheduled = {}
        for task in pairs(due) do task() end
    end
    ui_manager.currently_scrolling = true
    for drag = 81, 83 do
        clock = evening + drag
        timed:onPosUpdate(0, 42)
        nextTick()
        checkAgain()
    end
    ui_manager.currently_scrolling, pos = false, '/body/p[9]/text().5'
    clock = evening + 89
    checkAgain()
    assert(timed:captureOpenBook(false).captured_at == evening + 83, 'a drag is dated when the text last moved')
    assert(next(scheduled) == nil and #ticks == 0, 'and nothing keeps checking afterwards')
end

-- A book closed before the tick must not lend its move to the next one.
timed:onPageUpdate(43)
local closed = timed.ui.document
timed.ui.document, pos = { file = '/books/Next.epub', info = { has_pages = false } }, '/body/p[1]'
timed:recordOpenedPosition()
nextTick()
clock = evening + 90
assert(timed:captureOpenBook(false, true).captured_at == evening + 90)
assert(timed.position_observed_at == evening + 90, 'the next book starts its own clock')
timed.ui.document = closed
timed:recordOpenedPosition()

-- Opening a book, or switching automatic sync on, must not fetch an older
-- place over reading that could not be sent yet.
do
    local opened = instance({ auto_sync = true, server = 'http://library', username = 'reader', password = 'app' })
    local pulls = 0
    opened.ui.getCurrentPage = function() return 1 end
    opened.ui.document.info = { has_pages = false }
    opened.ui.rolling = { getLastProgress = function() return '/body/p[3]' end, getLastPercent = function() return .3 end }
    for _, name in ipairs({ 'registerEvents', 'markOpened', 'syncDeviceCapabilities', 'checkDeliveriesIfDue' }) do
        opened[name] = function() end
    end
    opened.rescueOpenedPlaceholder = function() return false end
    opened.getProgress = function() pulls = pulls + 1 end
    opened.flushPending = function(_, done) done(false, 'HTTP 503') end
    local digest = opened:getDocumentDigest()
    online = true
    opened:writePending({ [digest] = { document = digest, owner = opened:accountOwner(), seq = 1,
        progress = '/body/p[3]', percentage = .3, captured_at = evening } })
    opened:onReaderReady()
    nextTick()
    assert(pulls == 0, 'an unsent place is not replaced when its book opens')
    local menu = {}
    opened:addToMainMenu(menu)
    local toggle = assert(find({ menu.cwng_progress_sync }, 'Sync reading automatically'))
    opened.settings.auto_sync = false
    toggle.callback()
    assert(pulls == 0, 'nor when automatic sync is switched on')
    opened:writePending({})
    opened:onReaderReady()
    nextTick()
    assert(pulls == 1, 'with nothing waiting the place is fetched')
    online = false
end

-- Read while the device clock stood at 1970, or ahead; corrected since.
moveTo('/body/p[10]', 40, 'onPageUpdate')
clock = evening + 100
assert(timed:captureOpenBook(false, true) and timed.position_observed_at == evening + 100, 'a 1970 reading time is not kept')
moveTo('/body/p[11]', evening + 90000, 'onPageUpdate')
clock = evening + 110
timed.opened_progress = nil
assert(timed:captureOpenBook(false).captured_at == evening + 110, 'nor is one from the future')
env.os = nil

local managed = instance({ document_matching = 'filename' })
assert(managed:libraryProbe().digest('/books/download.epub.cwngsync.part') == 'binary</books/download.epub.cwngsync.part>',
    'download verification and managed-file ownership always hash bytes even in filename mode')

local inventory = managed:buildInventory({ '/books/Title - Author.epub' }, '/books')
assert(#inventory == 1 and inventory[1].checksum == nameDigest('Title - Author.epub'),
    'inventory identifies sideloaded copies by the selected matching channel')
assert(managed:getDocumentContentDigest('/books/Title - Author.epub') == 'binary</books/Title - Author.epub>',
    'content verification remains binary for the same filename-mode book')
print('document matching identity/content seam tests passed')

if real_md5 then
    assert(nameDigest('More Everything Forever - Adam Becker.epub') == '9ea1b31e133214bb1169acce6ff4affb',
        'real KOReader sha2 must agree with the server filename-channel oracle')
    print('real KOReader SHA2 filename oracle passed')
end

-- Editing the actual Advanced-menu destination invalidates the old sign-in.
do
    local old="https://old.invalid"
    local plugin=instance({server=old,username="reader",password="synthetic"})
    plugin.restoreSleepScreen=function() return true end
    plugin.registerEvents=function() end
    plugin.checkBuiltinProgressSync=function() end
    local paired=0
    plugin.showConnectChoices=function() paired=paired+1 end
    plugin:setServer(old.."/")
    assert(plugin.settings.password=="synthetic" and paired==0)
    local setting = assert(find(plugin:getAdvancedMenuItems(), "Set NextGen Server"))
    local refreshed = 0
    local menu = {
        onInput = function(_, options) options.callback("new.invalid") end,
        updateItems = function() refreshed = refreshed + 1 end,
    }
    assert(type(setting.callback) == "function", "the address editor can refresh its parent menu")
    setting.callback(menu)
    assert(refreshed == 1, "changing the address refreshes Login in the still-open menu")
    assert(plugin.settings.server=="https://new.invalid")
    assert(not plugin.settings.password and not plugin.settings.username and paired==1)
    assert(not plugin:isConfigured() and not data.cwngsync.password)
end

-- Advanced Login after declining the immediate reconnect restores the actual
-- capture handlers for a book that is already open.
do
    local reader = instance({ server = "https://reader.invalid", auto_sync = true })
    reader.path = "."
    reader._onCloseDocument = function() end
    reader._onPageUpdate = function() end
    reader._onSuspend = function() end
    reader.restoreSleepScreen = function() return true end
    reader.checkBuiltinProgressSync = function() end
    reader.signInAccepted = function() end
    reader:registerEvents()
    assert(not reader.onCloseDocument)
    reader:doLogin("reader", "synthetic")
    assert(reader.onCloseDocument == reader._onCloseDocument and reader.onPageUpdate == reader._onPageUpdate
        and reader.onSuspend == reader._onSuspend, "successful sign-in restores automatic capture")
end

-- Switching from an open book preserves the previous reader's latest page
-- and starts the next connection without the previous reader's debounce.
do
    local reader = instance({ server = "https://reader.invalid", username = "first", password = "synthetic",
        auto_sync = true }, "/books/Account switch.epub")
    local page, online_passes = "page1", 0
    local summary = { status = "reading" }
    reader.ui.doc_settings = { readSetting = function(_, key) if key == "summary" then return summary end end }
    reader.path = "."
    reader.ui.document.info = { has_pages = false }
    reader.ui.rolling = { getLastProgress = function() return page end, getLastPercent = function() return .2 end }
    reader.restoreSleepScreen = function() return true end
    reader.checkBuiltinProgressSync = function() end
    reader.signInAccepted = function() end
    reader.flushPending = function() online_passes = online_passes + 1 end
    reader.cancelSleepScreenSync = function() end
    reader.syncSleepScreen = function() end
    reader.periodic_push_task = function() reader:queueOpenBook(false) end
    online = true
    reader:recordOpenedPosition()
    reader:onDeviceOnline(true)
    page = "page2"
    summary.status = "complete"
    reader:schedulePeriodicPush()
    reader:_onNetworkConnected()
    reader:logout()
    assert(not scheduled[reader.periodic_push_task], "the outgoing account's capture timer is canceled")
    reader:doLogin("second", "synthetic")
    assert(reader.online_retry_task and scheduled[reader.online_retry_task],
        "sign-in schedules reconciliation even when it retired the old reconnect event")
    reader.online_retry_task()
    assert(online_passes == 2, "the new connection is not debounced by the previous account")
    local digest = reader:getDocumentDigest()
    reader:recordOpenBook(false)
    assert(not reader:readPending()[digest], "unchanged progress and completion stay with the previous reader")
    reader.settings.username = "first"
    local saved = reader:readPending()[digest]
    assert(saved.progress == "page2" and saved.status == "finished", "the prior account retains its changes")
    online = false
end

-- A folder the reader chose for downloaded books can hold their own books too.
-- The report of what is on the device names only the library's (#2522).
do
    local on_disk = { '/mine/Title - Author [12].epub', '/mine/Title - Author [12] (2).epub', '/mine/My diary.epub' }
    package.loaded.util = nil
    local util_stub = { directoryExists = function() return true end,
        findFiles = function(_, report) for _, path in ipairs(on_disk) do report(path) end end }
    local original = env.require
    env.require = function(name)
        if name == 'util' then return util_stub end
        if name == 'document/documentregistry' then return { hasProvider = function() return true end } end
        return original(name)
    end
    local fresh = assert(loadfile('../main.lua', 't', env))()
    local settings = { library_enabled = true, library_root = '/covers', books_folder = '/mine' }
    local r = setmetatable({ settings_key = 'cwngsync', settings = settings, libraryEnabled = function() return true end,
        getLibraryRoot = function() return '/covers' end, getBooksFolder = function() return settings.books_folder end,
        booksFolderAway = function() return false end, libraryPlaceholderTest = function() return nil end },
        { __index = fresh })
    local paths, root = r:getInventoryBooks()
    assert(root == '/mine' and table.concat(paths, '|') == on_disk[1] .. '|' .. on_disk[2],
        "the reader's own books must not be reported")
    settings.books_left_by = { folder = '/mine', names = { ['Title - Author [12].epub'] = 'http://other|ann' } }
    paths = r:getInventoryBooks()
    assert(#paths == 1 and paths[1] == on_disk[2], 'a book another account left there is not reported')
    settings.books_left_by = { folder = '/mine', names = {}, owner = 'http://other|ann' }
    assert(#r:getInventoryBooks() == 0, "nor any while which ones they left is not known")
    settings.books_left_by, settings.books_folder = nil, '/covers'
    assert(#r:getInventoryBooks() == 3, 'the library folder is reported whole, as before')
    env.require = original
end
print('device report tests passed')
