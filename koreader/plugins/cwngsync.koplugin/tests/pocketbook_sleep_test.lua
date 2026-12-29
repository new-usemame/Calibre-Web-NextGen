-- A PocketBook switches Wi-Fi off while a page is read, and its KOReader puts
-- the device to sleep without telling any plugin (#2972). The reader's place
-- must still reach the server when they press the power button, with
-- "Turn on Wi-Fi to send my place" on.
--
-- Run from cwngsync.koplugin: lua tests/pocketbook_sleep_test.lua
package.path = "./?.lua;../?.lua;" .. package.path
local function noop() end
local function yes() return true end

local device = { model = "PocketBook", hasWifiToggle = yes, hasSeamlessWifiToggle = yes, isPocketBook = yes }
local net = {}
local scheduled = {}
local ui = {
    nextTick = function(_, f) f() end,
    unschedule = noop,
    scheduleIn = function(_, _, f) scheduled[#scheduled + 1] = f end,
}
package.loaded.device = device
package.loaded.docsettings = {}
package.loaded.json = {}
package.loaded.logger = { info = noop, warn = print, dbg = noop }
package.loaded["ui/network/manager"] = net
package.loaded["ui/uimanager"] = ui
local AutoSync = require("cwng_auto_sync")

local storage = { wifi_enable_action = "prompt" }
G_reader_settings = {
    readSetting = function(_, k) return storage[k] end,
    saveSetting = function(_, k, v) storage[k] = v end,
    delSetting = function(_, k) storage[k] = nil end,
    flush = noop,
}

-- KOReader's NetworkMgr on a PocketBook: NetConnect returns at once, the route
-- comes a moment later, and an attempt in progress is marked pending_connection.
local link, route, attempts, finish_connecting
function net:isConnected() return link and route end
function net:enableWifi(cb)
    attempts = attempts + 1
    link, self.pending_connection = true, true
    finish_connecting = function()
        route, self.pending_connection, finish_connecting = true, false, nil
        cb()
    end
    return true
end
function net:goOnlineToRun(cb)
    if storage.wifi_enable_action ~= "turn_on" then return false end
    if not self.pending_connection then attempts = attempts + 1 end
    finish_connecting = nil -- it cancels the pending check and polls itself
    link, route, self.pending_connection = true, true, false
    cb()
    return true
end

local page, puts
local client = {
    get_progress = function(_, _, _, _, _, _, reply) reply(true, nil) end,
    update_progress = function(_, _, _, _, progress, _, _, _, reply)
        assert(net:isConnected(), "sent only while connected")
        puts[#puts + 1] = progress
        reply(true, {})
    end,
}

local function reader()
    local p = setmetatable({
        settings = { username = "reader", password = "app", auto_sync = true, wifi_to_send = true },
        ui = { document = {}, doc_settings = { readSetting = noop } },
        device_id = "pb", accountOwner = function() return "reader" end,
        isConfigured = yes, hasCurrentDocument = yes,
        getDocumentDigest = function() return "book" end,
        getCurrentDocumentFile = function() return "book.epub" end,
        getLastProgress = function() return page end,
        getLastPercent = function() return 0.41 end,
        newSyncClient = function() return client end,
        onSuspend = noop, onResume = noop, -- automatic sync registered
        cancelSleepScreenSync = noop,
    }, { __index = AutoSync })
    AutoSync.cancelPendingFlush(p)
    storage.cwngsync_pending = nil
    link, route, attempts, finish_connecting, puts, scheduled = false, false, 0, nil, {}, {}
    net.pending_connection = false
    page = "40"
    p:recordOpenedPosition()
    page = "41"
    return p
end

local function assertEqual(actual, expected, message)
    if actual ~= expected then
        error(string.format("%s\nexpected: %s\nactual: %s", message, tostring(expected), tostring(actual)), 2)
    end
end

local function testPressingPowerSendsThePlace()
    local slept, woke = 0, 0
    ui.event_handlers = {
        Suspend = function() slept = slept + 1 end,
        Resume = function() woke = woke + 1 end,
    }
    local p = reader()
    p:installSleepHook()
    p:installSleepHook() -- a second reader instance must not wrap twice
    ui.event_handlers.Suspend()
    assertEqual(puts[1], "41", "the page read before sleep went out")
    assertEqual(slept, 1, "the device still goes to sleep, once")
    ui.event_handlers.Resume()
    assertEqual(woke, 1, "and still wakes, once")
end

local function testSleepSendsNothingWithAutomaticSyncOff()
    ui.event_handlers = { Suspend = noop, Resume = noop }
    local p = reader()
    p.onSuspend = nil
    p:installSleepHook()
    ui.event_handlers.Suspend()
    assertEqual(attempts, 0, "Wi-Fi is not turned on")
    assertEqual(#puts, 0, "nothing is sent")
end

local function testOtherDevicesAreLeftAlone()
    device.isPocketBook = function() return false end
    local suspend = noop
    ui.event_handlers = { Suspend = suspend, Resume = noop }
    reader():installSleepHook()
    assertEqual(ui.event_handlers.Suspend, suspend, "their KOReader already tells plugins")
    device.isPocketBook = yes
end

local function testClosingWhileWifiIsStillComingUpSends()
    local p = reader()
    p:sendOpenBookWhileReading() -- a few pages ago: Wi-Fi turned on, route not up yet
    assertEqual(net.pending_connection, true, "a connection is on its way")
    p:sendOpenBookOnClose() -- KOReader quits right after this
    assertEqual(puts[1], "41", "the close waits for it instead of giving up")
end

local function testWakingTurnsWifiOnForWhatIsStillWaiting()
    local p = reader()
    p:queueOpenBook(false) -- offline: it waits in the queue
    p:onlineSoon()
    while #scheduled > 0 do table.remove(scheduled, 1)() end
    assertEqual(attempts, 1, "after the device did not rejoin by itself")
    finish_connecting()
    assertEqual(puts[1], "41", "the waiting place went out")
    assertEqual(next(p:readPending()), nil, "and left the queue")
end

testPressingPowerSendsThePlace()
testSleepSendsNothingWithAutomaticSyncOff()
testOtherDevicesAreLeftAlone()
testClosingWhileWifiIsStillComingUpSends()
testWakingTurnsWifiOnForWhatIsStillWaiting()
print("pocketbook_sleep tests passed")
