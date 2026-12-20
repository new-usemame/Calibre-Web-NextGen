-- Drive the shipped plugin class through its online and manual-sync entry
-- points. The fake transport returns the protocol's report/manifest/image/ack
-- payloads; assertions observe KOReader settings, persisted settings, and files.
package.path = table.concat({ "../?.lua", "./?.lua", package.path }, ";")

local function copy(value)
    if type(value) ~= "table" then return value end
    local result = {}
    for key, item in pairs(value) do result[key] = copy(item) end
    return result
end

local function assertEqual(actual, expected, message)
    if actual ~= expected then
        error(string.format("%s\nexpected: %s\nactual: %s",
            message, tostring(expected), tostring(actual)), 2)
    end
end

local function readFile(path)
    local file = assert(io.open(path, "rb"))
    local bytes = file:read("*a")
    file:close()
    return bytes
end

local originals = {
    screensaver_type = "random_image",
    screensaver_img_background = "black",
    screensaver_show_message = true,
    screensaver_stretch_images = true,
    screensaver_rotate_auto_for_best_fit = true,
    screensaver_message = "Good night, reader",
    screensaver_dir = "/user/pictures",
    screensaver_cycle_index = 4,
    screensaver_stretch_limit_percentage = 31,
}

local settings = { data = copy(originals), durable = copy(originals) }
function settings:has(key) return self.data[key] ~= nil end
function settings:hasNot(key) return self.data[key] == nil end
function settings:readSetting(key, default)
    local value = self.data[key]
    if value == nil then return default end
    return value
end
function settings:saveSetting(key, value) self.data[key] = value end
function settings:delSetting(key) self.data[key] = nil end
function settings:flush()
    self.durable = copy(self.data)
    return true
end
_G.G_reader_settings = settings

local root = os.tmpname()
os.remove(root)
assert(os.execute("mkdir -p " .. root))
local first_image = readFile("fixtures/sleep-screen.png")
local replacement_image = readFile("fixtures/sleep-screen-replacement.png")
local asset_by_revision = { ["revision-1"] = first_image, ["revision-2"] = replacement_image }
local initial_manifest = {
    revision = "revision-1", state = "image", width = 8, height = 12,
    content_type = "image/png", size = #first_image, sha256 = "digest-1",
    download_path = "/syncs/sleep-screen/image?revision=revision-1", etag = '"manifest-1"',
}
local desired = copy(initial_manifest)
local acked = {}
local calls, worker_calls, manifest_etag = {}, {}, nil
local in_worker = false

local function count(name)
    calls[name] = (calls[name] or 0) + 1
    if in_worker then worker_calls[name] = (worker_calls[name] or 0) + 1 end
end

local transport = {}

function transport:authorize()
    count("authorize")
    return true, { sleep_screen_v1 = true }
end

function transport:_sleep_screen_request(_, _, _, _, method, path, body, etag, target)
    count(method .. " " .. path)
    if method == "PUT" then return true, {} end
    if method == "POST" then
        acked[#acked + 1] = copy(body)
        return true, {}
    end
    if target then
        local file = assert(io.open(target, "wb"))
        file:write(asset_by_revision[desired.revision])
        file:close()
        return true, { status = 200 }
    end
    manifest_etag = etag
    if etag == desired.etag then return true, { status = 304, etag = etag } end
    return true, copy(desired)
end

local function install(name, value)
    package.preload[name] = function() return value end
    package.loaded[name] = nil
end

local connected = true
local scheduled, workers = {}, {}
local now = 1000
local real_time = os.time
os.time = function() return now end
local function runScheduled()
    local tasks = scheduled
    scheduled = {}
    for fn in pairs(tasks) do fn() end
end
local function finishWorkers()
    while next(workers) or next(scheduled) do
        for pid, worker in pairs(workers) do
            if worker then
                in_worker = true
                worker()
                in_worker = false
                workers[pid] = false
            end
        end
        runScheduled()
    end
end
install("device", {
    model = "Kindle Paperwhite", home_dir = root,
    isKindle = function() return true end,
    isKobo = function() return false end,
    isEmulator = function() return false end,
    supportsScreensaver = function() return true end,
    screen = { getWidth = function() return 8 end, getHeight = function() return 12 end },
})
install("datastorage", { getFullDataDir = function() return root end, getSettingsDir = function() return root .. "/settings" end })
install("ui/network/manager", {
    isConnected = function() return connected end,
    runWhenConnected = function(_, fn) if connected then fn() end end,
    willRerunWhenOnline = function() return false end,
})
install("ui/uimanager", {
    nextTick = function(_, fn) scheduled[fn] = true end,
    scheduleIn = function(_, _, fn) scheduled[fn] = true end,
    unschedule = function(_, fn) if fn then scheduled[fn] = nil end end,
    setInputTimeout = function() end,
    show = function() end,
})
install("logger", { info = function() end, warn = function() end, dbg = function() end })
install("gettext", function(text) return text end)
local packets = {}
install("json", {
    encode = function(value)
        packets[#packets + 1] = copy(value)
        return tostring(#packets)
    end,
    decode = function(value) return copy(packets[tonumber(value)]) end,
})
local uuid = 0
install("random", { uuid = function() uuid = uuid + 1; return "runtime-test-" .. uuid end })
install("ffi/sha2", { md5 = function() return "stable-test-md5" end, sha256 = function() return "digest-1" end })
install("libs/libkoreader-lfs", {
    attributes = function(path)
        if path == root or path:match("/cwngsync$") or path:match("/sleep%-screen$") then
            return { mode = "directory" }
        end
        local file = io.open(path, "rb")
        if not file then return nil end
        local size = file:seek("end")
        file:close()
        return { mode = "file", size = size, modification = 0 }
    end,
    mkdir = function(path) return os.execute("mkdir -p " .. path) end,
    rmdir = function(path) return os.execute("rmdir " .. path) end,
    dir = function() return function() return nil end end,
})
install("util", {
    directoryExists = function(path)
        return path == root or path:match("/cwngsync$") ~= nil or path:match("/sleep%-screen$") ~= nil
    end,
    makePath = function(path) return os.execute("mkdir -p " .. path) end,
    writeToFile = function(contents, path)
        local file = io.open(path, "wb")
        if not file then return false end
        local ok = file:write(contents)
        local closed = file:close()
        return ok ~= nil and closed ~= nil
    end,
})
local next_pid = 0
install("ffi/util", {
    template = function(text) return text end,
    df = function() return 1024 * 1024, 1024 * 1024, 1024 * 1024 end,
    runInSubProcess = function(fn)
        next_pid = next_pid + 1
        workers[next_pid] = fn
        return next_pid
    end,
    isSubProcessDone = function(pid)
        if workers[pid] then return false end
        workers[pid] = nil
        return true
    end,
    terminateSubProcess = function(pid) workers[pid] = false end,
})
install("ui/widget/container/widgetcontainer", {
    extend = function(_, class) class.__index = class; return class end,
})
install("ui/widget/infomessage", { new = function(_, fields) return fields end })
install("ui/widget/confirmbox", { new = function(_, fields) return fields end })
install("ui/event", {})
install("event", {})
install("dispatcher", {})
install("pluginloader", {})
install("migration", {})
install("Migration", { canStart = function() return true end, migrateSettings = function() return nil end })
install("device_identity", { settle = function() return false end })
install("ffi/archiver", {})
install("docsettings", {})
install("cwng_home", {})
install("cwng_setup", {})
install("cwng_setup_flow", {})
install("cwng_library_runtime", {
    accountOwner = function(self) return self.settings.server .. "|" .. self.settings.username end,
    newSyncClient = function() return transport end,
    isConfigured = function(self)
        return self.settings and self.settings.server and self.settings.username and self.settings.password
    end,
    libraryEnabled = function(self) return self.settings and self.settings.library_enabled == true end,
})
install("booklist", {})
install("ui/widget/booklist", {})
install("ui/widget/confirmbox", {})
install("ui/widget/multiinputdialog", {})
install("ui/widget/buttondialog", {})
install("ui/widget/inputdialog", {})
install("apps/reader/readerui", {})
install("apps/filemanager/filemanager", {})
install("apps/filemanager/filemanagerutil", {})
install("ui/time", { s = function(value) return value end })
install("time", { s = function(value) return value end })
install("bit", {})
install("optmath", {})
install("Spore", {})
local socket_timeouts = {}
install("socketutil", {
    set_timeout = function(_, block, total) socket_timeouts = {block, total} end,
    reset_timeout = function() socket_timeouts = {} end,
})
setmetatable(transport, { __index = require("CWNGSyncClient") })
install("CWNGSyncClient", { new = function() return transport end })
install("server_capabilities", { gatesEnforced = function() return false end, remember = function() end })

local Plugin = require("main")
local plugin = setmetatable({
    ui = { document = true, menu = { registerToMainMenu = function() end } },
    path = ".",
    device_id = "sleep-reader-1",
    settings = {
        server = "https://cwng.invalid", username = "reader", password = "app-password",
        auto_sync = true, library_enabled = false,
    },
}, Plugin)
plugin.flushPending = function(_, done) if done then done(true) end end
plugin.getDeliveryRootPath = function() return nil end
plugin.collectDeliveries = function() end
plugin.hasCurrentDocument = function() return false end
plugin.showConnectChoices = function() error("runtime test should remain connected") end
plugin.bundlePending = function() return false end
plugin:registerEvents()

local function assertManaged(path, expected_message)
    assertEqual(settings:readSetting("screensaver_type"), "document_cover",
        expected_message .. ": KOReader selects its document-cover image renderer")
    local active = settings:readSetting("screensaver_document_cover")
    assert(type(active) == "string" and active:sub(1, #root) == root,
        expected_message .. ": the configured image belongs to KOReader's data directory")
    local file = assert(io.open(active, "rb"), expected_message .. ": the managed image exists")
    file:close()
    assertEqual(settings:readSetting("screensaver_img_background"), "white", expected_message .. ": white background")
    assertEqual(settings:readSetting("screensaver_show_message"), false, expected_message .. ": no overlay message")
    assertEqual(settings:readSetting("screensaver_stretch_images"), false, expected_message .. ": aspect is preserved")
    assertEqual(settings:readSetting("screensaver_rotate_auto_for_best_fit"), false, expected_message .. ": no extra rotation")
    assertEqual(settings.durable.screensaver_type, "document_cover", expected_message .. ": settings reached durable storage")
    assertEqual(settings.durable.screensaver_document_cover, active, expected_message .. ": image path reached durable storage")
    assertEqual(settings.durable.screensaver_img_background, "white", expected_message .. ": background reached durable storage")
    assertEqual(settings.durable.screensaver_show_message, false, expected_message .. ": message state reached durable storage")
    assertEqual(settings.durable.screensaver_stretch_images, false, expected_message .. ": stretch state reached durable storage")
    assertEqual(settings.durable.screensaver_rotate_auto_for_best_fit, false, expected_message .. ": rotation state reached durable storage")
    return active
end

local function testSleepScreen()
    plugin:onResume()
    runScheduled()
    assertEqual(calls.authorize, nil, "wake handler and its scheduled online task do not run authorization on the UI thread")
    assertEqual(calls["GET /syncs/sleep-screen"], nil, "wake does not fetch the manifest on the UI thread")
    finishWorkers()
    local first_active = assertManaged("first sync", "online sync applies the saved sleep screen")
    assertEqual(calls.authorize, 1, "wake authorizes the first check")
    assertEqual(calls["PUT /syncs/sleep-screen/device"], 1, "wake reports capabilities the first time")
    assertEqual(calls["GET /syncs/sleep-screen"], 1, "wake checks for a manifest")
    assertEqual(worker_calls["GET " .. desired.download_path], 1, "the worker downloads the image")
    assertEqual(worker_calls["POST /syncs/sleep-screen/ack"], 1, "the worker sends the receipt")
    assertEqual(settings:readSetting("screensaver_message"), originals.screensaver_message,
        "takeover leaves the user's message text alone")
    assertEqual(settings:readSetting("screensaver_dir"), originals.screensaver_dir,
        "takeover leaves the random-image directory alone")
    assertEqual(settings:readSetting("screensaver_cycle_index"), originals.screensaver_cycle_index,
        "takeover leaves random-image cycling alone")

    settings:saveSetting("screensaver_type", "random_image")
    now = now + 30
    plugin:onNetworkConnected()
    finishWorkers()
    assertEqual(calls.authorize, 1, "reconnect reuses the successful capability report")
    assertEqual(calls["PUT /syncs/sleep-screen/device"], 1, "reconnect skips reporting unchanged capabilities")
    assertEqual(manifest_etag, '"manifest-1"', "reconnect checks a cached manifest conditionally")
    assertEqual(calls["GET " .. desired.download_path], 1, "unchanged image is downloaded only once")
    assertEqual(settings:readSetting("screensaver_type"), "random_image",
        "a repeated manifest does not continually overwrite a user's later setting change")

    desired = {
        revision = "revision-2", state = "image", width = 8, height = 12,
        content_type = "image/png", size = #replacement_image, sha256 = "digest-1",
        download_path = "/syncs/sleep-screen/image?revision=revision-2", etag = '"manifest-2"',
    }
    now = now + 30
    plugin:onNetworkConnected()
    finishWorkers()
    local replacement_active = assertManaged("online change", "next reconnect installs a changed image")
    assert(replacement_active ~= first_active, "replacement uses a new managed image path")
    assertEqual(calls.authorize, 1, "changed image does not require a new capability report")

    desired = copy(initial_manifest)
    desired.revision = "revision-manual"
    desired.download_path = "/syncs/sleep-screen/image?revision=revision-manual"
    desired.etag = '"manifest-manual"'
    asset_by_revision[desired.revision] = first_image
    plugin:syncEverythingNow()
    assertEqual(calls.authorize, 2, "manual Sync now authorizes immediately despite a recent automatic check")
    assertEqual(calls["PUT /syncs/sleep-screen/device"], 2, "manual Sync now reports capabilities immediately")
    assertEqual(calls["GET /syncs/sleep-screen"], 4, "manual Sync now checks the manifest immediately")
    local manual_active = assertManaged("manual change", "manual Sync now installs a changed image immediately")
    assert(manual_active ~= replacement_active, "manual replacement uses a new managed image path")
    assertEqual(settings.durable.screensaver_message, originals.screensaver_message,
        "replacement keeps the first pre-CWNG snapshot rather than snapshotting CWNG settings")

    desired = { revision = "revision-3", state = "remove", etag = '"manifest-3"' }
    connected = false
    plugin:syncEverythingNow()
    assertEqual(settings:readSetting("screensaver_type"), "document_cover",
        "offline manual sync leaves the last working image installed")
    assertEqual(settings:readSetting("screensaver_document_cover"), manual_active,
        "offline removal does not delete the active image")
    connected = true
    now = now + 30
    plugin:onNetworkConnected()
    finishWorkers()
    for key, value in pairs(originals) do
        assertEqual(settings:readSetting(key), value, "remove restores original setting " .. key)
        assertEqual(settings.durable[key], value, "remove durably restores original setting " .. key)
    end
    assertEqual(settings:readSetting("screensaver_document_cover"), nil,
        "remove deletes a previously absent document-cover setting")
    assertEqual(settings.durable.screensaver_document_cover, nil,
        "remove durably deletes the previously absent document-cover setting")
    assertEqual(settings:readSetting("screensaver_message"), originals.screensaver_message,
        "remove keeps unrelated user settings unchanged")
    assert(#acked > 0, "the runtime acknowledges a persisted apply or restore")
end

local function testCachedReconnect()
    plugin:syncEverythingNow()
    assertEqual(calls["GET " .. desired.download_path], 1, "manual sync initially retrieves the image")
    calls, worker_calls = {}, {}
    settings.data = copy(settings.durable)
    package.loaded["main"] = nil
    package.loaded["sleep_screen"] = nil
    package.loaded["cwng_auto_sync"] = nil
    setmetatable(plugin, require("main"))
    plugin:registerEvents()
    plugin:onNetworkConnected()
    finishWorkers()
    assertEqual(calls.authorize, nil, "a repeat connection needs no authorization probe for a known capability")
    assertEqual(calls["PUT /syncs/sleep-screen/device"], nil, "a repeat connection needs no capability report")
    assertEqual(calls["GET /syncs/sleep-screen"], 1, "a repeat connection only checks for changes")
    assertEqual(manifest_etag, desired.etag, "the stored ETag makes the reconnect conditional")
    assertEqual(calls["GET " .. desired.download_path], nil, "reconnect sends no image request")
end

local function testQueueOnExit(event)
    local current_book, other_book = "book-digest", "other-digest"
    local file = "/books/example.epub"
    plugin.flushPending = nil
    plugin.hasCurrentDocument = function() return true end
    plugin.getDocumentDigest = function() return current_book end
    plugin.getCurrentDocumentFile = function() return file end
    plugin.getLastProgress = function() return "page42" end
    plugin.getLastPercent = function() return 0.42 end
    plugin.getProgress = function() end
    plugin.getLibraryState = function() return { books = {} } end
    plugin.settings.sync_annotations = true
    local doc_settings = { summary = { status = "complete" } }
    plugin.ui.doc_settings = {
        readSetting = function(_, key) return doc_settings[key] end,
        saveSetting = function(_, key, value) doc_settings[key] = value end,
    }
    plugin.ui.document = { file = file }
    require("apps/reader/readerui").instance = plugin.ui
    install("device_annotations", {
        getProvider = function()
            return { push_all_local = true, readAll = function()
                return { { annotation_id = "highlight-id", highlighted_text = "keep me" } }
            end }
        end,
    })
    local pending = {
        [other_book] = { document = other_book, progress = "page12", percentage = 0.12, seq = 1,
            owner = plugin:accountOwner() },
    }
    -- Disconnect used to capture only progress. Give both original handlers
    -- an open book with a pending highlight, as well as a second queued book.
    pending[current_book] = { document = current_book, seq = 1, owner = plugin:accountOwner(),
        annotations = { list = { { annotation_id = "highlight-id", highlighted_text = "keep me" } }, deletions = {} } }
    plugin:writePending(pending)

    local requests, hold, late_response, refuse_status = {}, false, nil, false
    local spore = {}
    function spore:reset_middlewares() self.async = false end
    function spore:enable(name) if name == "AsyncHTTP" then self.async = true end end
    local function request(method, params)
        requests[#requests + 1] = { method = method, params = params, timeouts = socket_timeouts, async = spore.async }
        return { status = 200, body = {} }
    end
    function spore:get_progress(params)
        request("get_progress", params)
        if hold then
            local thread = coroutine.running()
            late_response = function() assert(coroutine.resume(thread)) end
            coroutine.yield()
        end
        return { status = 404 }
    end
    function spore:update_progress(params) return request("update_progress", params) end
    function spore:update_read_status(params)
        local response = request("update_read_status", params)
        if refuse_status then response.status = 503 end
        return response
    end
    function spore:push_annotations(params) return request("push_annotations", params) end
    transport.client = spore
    local ui_manager = require("ui/uimanager")
    ui_manager.looper = {}

    plugin[event](plugin)
    local inline_count, scheduled_at_return = #requests, next(scheduled)
    connected = false
    runScheduled()
    assertEqual(#requests, inline_count, event .. " starts no requests after returning and losing Wi-Fi")
    assertEqual(scheduled_at_return, nil, event .. " leaves no queued continuation")
    assertEqual(inline_count, 3, event .. " sends one progress pair and the changed status inline")
    for index, method in ipairs({ "get_progress", "update_progress", "update_read_status" }) do
        local r = requests[index]
        assertEqual(r.method, method, "inline request order")
        assertEqual(r.params.document, current_book, "the handler only sends the open book")
        assertEqual(r.async, false, "inline transport bypasses AsyncHTTP even when a looper exists")
        assertEqual(r.timeouts[1], 2, "inline uses the progress block timeout")
        assertEqual(r.timeouts[2], 5, "inline uses the progress total timeout")
    end
    assertEqual(requests[2].params.progress, "page42", "the handler sends the saved position")
    assertEqual(requests[2].params.percentage, 0.42, "the handler sends the saved percentage")
    assertEqual(requests[3].params.status, "finished", "the handler sends the changed read status")
    pending = (settings.durable.cwngsync_account_queues or {})[plugin:accountOwner()]
    assertEqual(pending[current_book].progress, nil, "sent progress is settled")
    assertEqual(pending[current_book].status, nil, "sent status is settled")
    assertEqual(pending[current_book].annotations.list[1].annotation_id, "highlight-id", "highlight stays queued")
    assertEqual(pending[other_book].progress, "page12", "the other book stays queued")

    connected = true
    plugin:onNetworkConnected()
    finishWorkers()
    local arrived = {}
    for index = inline_count + 1, #requests do
        local r = requests[index]
        arrived[r.method .. " " .. r.params.document] = r
    end
    assertEqual(#requests - inline_count, 3, "reconnect sends only the other book's progress pair and the deferred highlight")
    assertEqual(arrived["update_progress " .. other_book].params.progress, "page12", "other book goes out on reconnect")
    assertEqual(arrived["push_annotations " .. current_book].params.annotations[1].annotation_id, "highlight-id",
        "open book's highlight goes out on reconnect")
    assertEqual((settings.durable.cwngsync_account_queues or {})[plugin:accountOwner()], nil, "reconnect settles the remaining queue")

    doc_settings.summary.status = "new"
    refuse_status = true
    plugin[event](plugin)
    pending = (settings.durable.cwngsync_account_queues or {})[plugin:accountOwner()]
    assertEqual(pending[current_book].progress, nil, "status failure preserves settlement of the successful position")
    assertEqual(pending[current_book].status, "unread", "transient status failure leaves status queued")
    refuse_status = false
    local before_reconnect = #requests
    plugin:onNetworkConnected()
    finishWorkers()
    assertEqual(requests[before_reconnect + 1].method, "update_read_status", "reconnect retries status without resending progress")
    assertEqual((settings.durable.cwngsync_account_queues or {})[plugin:accountOwner()], nil, "the retried status and annotations settle")

    plugin.settings.sync_annotations = false
    local before_unchanged_status = #requests
    plugin[event](plugin)
    assertEqual(#requests - before_unchanged_status, 2, "an unchanged status needs only the progress pair")
    assertEqual((settings.durable.cwngsync_account_queues or {})[plugin:accountOwner()], nil, "an entry with no deferred work is removed")

    hold = true
    plugin:queueOpenBook(false)
    assert(late_response, "an earlier flush has a request in flight")
    hold = false
    connected = false
    plugin:onResume()
    plugin:onNetworkConnected()
    local before_exit = #requests
    plugin[event](plugin)
    late_response()
    assertEqual(next(scheduled), nil, "the handler cancels scheduled online work")
    assertEqual(#requests, before_exit, "the offline handler only records and late results start no requests")
    assertEqual((settings.durable.cwngsync_account_queues or {})[plugin:accountOwner()][current_book].progress, "page42", "interrupted flush leaves progress queued")
    connected = true
    plugin:onNetworkConnected()
    finishWorkers()
    assertEqual(requests[before_exit + 2].method, "update_progress", "an immediate reconnect sends the waiting progress")
    assertEqual((settings.durable.cwngsync_account_queues or {})[plugin:accountOwner()], nil, "the immediate reconnect settles progress")

    plugin:writePending({
        [other_book] = { document = other_book, progress = "page12", percentage = 0.12, seq = 1,
            owner = plugin:accountOwner() },
    })
    plugin:queueOpenBook(false)
    assert(next(scheduled), "a regular pending flush queues its next entry")
    connected = false
    plugin[event](plugin)
    assertEqual(next(scheduled), nil, "the transition cancels an already-queued flush continuation")
    connected = true
    plugin:onNetworkConnected()
    finishWorkers()
    assertEqual((settings.durable.cwngsync_account_queues or {})[plugin:accountOwner()], nil, "the canceled continuation's entries settle on reconnect")
    ui_manager.looper = nil
end

local function testCancelledWorker()
    plugin:onNetworkDisconnecting()
    plugin:onNetworkConnected()
    runScheduled()
    assert(next(workers), "reconnect starts the sleep-screen worker")
    plugin:onSuspend()
    finishWorkers()
    assertEqual(calls["GET /syncs/sleep-screen"], nil, "suspend cancels the pending worker")
    plugin:onResume()
    runScheduled()
    finishWorkers()
    assertEqual(calls["GET /syncs/sleep-screen"], 1, "wake can start a new worker immediately")
end

local cases = {
    wake = testSleepScreen,
    cache = testCachedReconnect,
    worker_cancel = testCancelledWorker,
    suspend = function() testQueueOnExit("onSuspend") end,
    disconnect = function() testQueueOnExit("onNetworkDisconnecting") end,
}
local passed, failure = xpcall(function()
    for _, name in ipairs(arg[1] and { arg[1] } or { "cache", "wake", "worker_cancel", "suspend", "disconnect" }) do
        calls, worker_calls = {}, {}
        settings.data, settings.durable = copy(originals), copy(originals)
        desired = copy(initial_manifest)
        now = now + 30
        cases[name]()
    end
end, debug.traceback)
os.time = real_time
os.execute("rm -rf " .. root)
if not passed then error(failure, 0) end
print("sleep screen runtime: wake, reconnect, manual sync, suspend, and disconnect passed")
