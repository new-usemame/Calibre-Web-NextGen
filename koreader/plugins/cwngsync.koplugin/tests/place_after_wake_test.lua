-- The place read elsewhere is offered when a book is opened or woken before
-- Wi-Fi is back (#1114), through the plugin's own event handlers.
package.path = '../?.lua;./?.lua;' .. package.path
local function stub()
    return setmetatable({}, { __index = function() return stub() end, __call = function() return stub() end })
end
local clock, tasks, online, data = 0, {}, false, {}
local ui_manager
ui_manager = {
    show = function(_, widget) if widget.ok_callback then ui_manager.offers = ui_manager.offers + 1 end end,
    scheduleIn = function(_, delay, task) tasks[#tasks + 1] = { at = clock + delay, run = task } end,
    nextTick = function(self, task) self:scheduleIn(0, task) end,
    unschedule = function(_, task)
        for index = #tasks, 1, -1 do if tasks[index].run == task then table.remove(tasks, index) end end
    end,
    getElapsedTimeSinceBoot = function() return 5000 + clock end,
}
local function wait(seconds)
    local stop = clock + seconds
    while true do
        local due
        for index, task in ipairs(tasks) do
            if task.at <= stop and (not due or task.at < tasks[due].at) then due = index end
        end
        if not due then break end
        local task = table.remove(tasks, due)
        clock = math.max(clock, task.at)
        task.run()
    end
    clock = stop
end

-- The other device read on to 60%. `answers` false: the request fails.
local server = {}
local client = {
    get_progress = function(_, _, _, _, _, _, reply)
        server.asked = server.asked + 1
        if not server.answers then return reply(false, nil, 'unreachable') end
        reply(true, { percentage = 0.6, progress = '/body/p[60]', device = 'Phone', device_id = 'phone', timestamp = 1790000500 })
    end,
}
local env
env = setmetatable({
    os = setmetatable({ time = function() return 1790000000 + clock end }, { __index = os }),
    G_reader_settings = {
        readSetting = function(_, key, default) return data[key] or default end,
        saveSetting = function(_, key, value) data[key] = value end, flush = function() end,
    },
    require = function(name)
        if name == 'ui/widget/container/widgetcontainer' then return { extend = function(_, value) return value end }
        elseif name == 'sync_logic' or name == 'cwng_pending' or name == 'cwng_library' or name == 'cwng_setup' then return require(name)
        elseif name == 'cwng_auto_sync' or name == 'cwng_library_runtime' then return env.load(name)
        elseif name == 'cwng_l10n' then return function(value) return value end
        elseif name == 'ui/network/manager' then return { isConnected = function() return online end }
        elseif name == 'ui/uimanager' then return ui_manager
        elseif name == 'ui/time' then return { s = function(value) return value end }
        elseif name == 'ui/widget/confirmbox' or name == 'ui/widget/infomessage' then return { new = function(_, value) return value end }
        elseif name == 'optmath' then return { roundPercent = function(value) return value end, round = function(value) return value end }
        elseif name == 'CWNGSyncClient' then return { new = function() return client end }
        elseif name == 'device' then return setmetatable({ model = 'Kobo' }, { __index = function() return function() return false end end })
        elseif name == 'device_identity' then return { settle = function() end }
        elseif name == 'device_annotations' then return { getProvider = function() end }
        elseif name == 'ffi/util' then return { template = function(value) return value end }
        end
        return stub()
    end,
}, { __index = _G })
function env.load(name) return assert(loadfile('../' .. name .. '.lua', 't', env))() end

-- KOReader with the plugin freshly loaded; its book stands at 30%.
local function reader()
    clock, tasks, online, data = 0, {}, false, {}
    ui_manager.offers, server.asked, server.answers = 0, 0, true
    local plugin = env.load('main')
    local function open()
        local instance = setmetatable({
            settings = { auto_sync = true, server = 'http://library', username = 'reader', password = 'app',
                sync_forward = 1, sync_backward = 3, pages_before_update = 10 },
            device_id = 'kobo', path = '.', pull_timestamp = 0, push_timestamp = 0, last_page_turn_timestamp = 0,
            ui = { getCurrentPage = function() return 30 end,
                document = { file = '/books/a.epub', info = { has_pages = false } },
                rolling = { getLastProgress = function() return '/body/p[30]' end, getLastPercent = function() return 0.3 end } },
        }, { __index = plugin })
        instance.isConfigured = function() return true end
        instance.libraryEnabled = function() return false end
        instance.accountOwner = function() return 'reader' end
        instance.getDocumentDigest = function() return 'book' end
        for _, name in ipairs({ 'markOpened', 'rescueOpenedPlaceholder', 'syncSleepScreen', 'cancelSleepScreenSync',
            'syncDeviceCapabilities', 'checkDeliveriesIfDue', 'syncAnnotations', 'bundlePending' }) do instance[name] = function() end end
        instance:onReaderReady()
        return instance
    end
    return open
end

-- Waking with the book open, or opening it right after waking. The device
-- rejoins Wi-Fi by itself and KOReader says nothing about it.
do
    local book = reader()()
    wait(2); online = true; wait(60)
    assert(ui_manager.offers == 1, 'a book opened before Wi-Fi is back is offered the other place once, got ' .. ui_manager.offers)
    assert(server.asked == 1, 'and the server is asked no more than that')
    book:onSuspend(); online = false; clock = clock + 3600
    book:onResume(); wait(5); online = true; wait(60)
    assert(ui_manager.offers == 2, 'waking in the open book offers it too')
end

-- KOReader reports the connection, but the first request still fails.
do
    local book = reader()()
    server.answers = false
    wait(1); online = true; book:onNetworkConnected(); wait(1)
    assert(server.asked == 1 and ui_manager.offers == 0)
    server.answers = true; wait(60)
    assert(ui_manager.offers == 1, 'a failed first request is followed by another')
end

-- The same when Wi-Fi was already there as the book opened.
do
    local open = reader()
    online, server.answers = true, false
    open(); wait(1); server.answers = true; wait(60)
    assert(server.asked == 2 and ui_manager.offers == 1, 'a failed request while opening is followed by another')
end

-- On a Wi-Fi the server can't be reached from, each try can hold the screen.
do
    local open = reader()
    online, server.answers = true, false
    local book = open(); wait(300)
    local round = server.asked
    assert(round <= 4, 'the tries end, got ' .. round)
    book:onCloseWidget(); open(); wait(200)
    assert(server.asked == round + 1, 'the next book only asks once while the server stays away')
    server.answers = true; wait(600)
    open(); wait(60)
    assert(ui_manager.offers == 1, 'back home, the next book gets its place')
end

-- A place that arrives late is applied without asking, if that was chosen,
-- unless the reader has begun to read.
for turned, offers in pairs({ [false] = 0, [true] = 1 }) do
    local book, jumped = reader()(), 0
    book.settings.sync_forward = 2
    book.syncToProgress = function() jumped = jumped + 1 end
    if turned then book.ui.rolling.getLastProgress = function() return '/body/p[31]' end end
    online = true; wait(60)
    assert(ui_manager.offers == offers and jumped == 1 - offers, 'reading already: ' .. tostring(turned))
end

-- Closing the book, or switching automatic sync off, ends the tries.
do
    local book = reader()()
    book:onCloseWidget(); online = true; wait(120)
    assert(server.asked == 0, 'a closed book asks nothing')
    book = reader()()
    book.settings.auto_sync = false; online = true; wait(120)
    assert(server.asked == 0, 'nothing is asked with automatic sync off')
end
print('place after wake tests passed')
