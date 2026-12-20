-- Which refusals let a queued change go, through AutoSync:deliverPending.
--
-- A change made offline (a read status, a position) waits in the queue until
-- the server takes it. A refusal that sending again cannot change drops it;
-- one that asks to try later must keep it, or the change is lost.

package.path = table.concat({ "../?.lua", "./?.lua", package.path }, ";")
package.loaded["device"] = { model = "Kindle" }
package.loaded["docsettings"] = {}
package.loaded["json"] = { decode = function() return {} end }
package.loaded["ui/network/manager"] = { isConnected = function() return true end }
package.loaded["ui/uimanager"] = { nextTick = function(_, f) f() end, scheduleIn = function() end, unschedule = function() end }
package.loaded["logger"] = { info = function() end, warn = function() end, dbg = function() end }

local AutoSync = require("cwng_auto_sync")

local function assertEqual(actual, expected, message)
    if actual ~= expected then
        error(string.format("%s\nexpected: %s\nactual: %s",
            message, tostring(expected), tostring(actual)), 2)
    end
end

-- Deliver a queued read status the server answers with `answer`.
local function deliverStatus(answer)
    local plugin = setmetatable({
        settings = { username = "reader", password = "app" },
        device_id = "device",
        bookIdFor = function() return 7 end,
        saveBookSetting = function() end,
    }, { __index = AutoSync })
    local client = {
        update_read_status = function(_, _, _, _, _, _, _, _, callback)
            callback(answer == nil, nil, answer)
        end,
    }
    local delivered
    plugin:deliverPending(client, { file = "/books/b.epub", book_id = 7, status = "finished" },
        function(ok) delivered = ok end)
    return delivered
end

local function testAChangeTheServerWillNeverTakeIsLetGo()
    assertEqual(deliverStatus(nil), true, "taken")
    assertEqual(deliverStatus("HTTP 404"), true, "a book the server no longer has: let go")
    assertEqual(deliverStatus("HTTP 422"), true, "a change the server cannot take: let go")
end

local function testAChangeTheServerAsksToSendLaterIsKept()
    for _, answer in ipairs({ "HTTP 408", "HTTP 425", "HTTP 429", "HTTP 401", "HTTP 403", "HTTP 503", "timeout" }) do
        assertEqual(deliverStatus(answer), false, answer .. " keeps the change queued")
    end
end

local function testAQueuedHighlightSaysWhichDeviceMadeIt()
    local plugin = setmetatable({
        settings = { username = "reader", password = "app" },
        device_id = "this-kindle",
        saveBookSetting = function() end,
    }, { __index = AutoSync })
    local pushed
    local client = {
        push_annotations = function(_, _, _, _, list, deleted, device, device_id, callback)
            pushed = { count = #list, device = device, device_id = device_id }
            callback(true, {}, nil)
        end,
    }
    local delivered
    plugin:deliverPending(client, { file = "/books/b.epub", document = "digest",
        annotations = { list = { { text = "mine" } }, deletions = {} } }, function(ok) delivered = ok end)
    assertEqual(delivered, true, "delivered")
    assertEqual(pushed and pushed.count, 1, "the highlight is pushed")
    assertEqual(pushed.device_id, "this-kindle", "with this device's id")
    assertEqual(pushed.device, "Kindle", "and its model")
end

-- A book open on page 42, as the reader left it last time.
local function openBook(highlights)
    local provider = { push_all_local = true, readAll = function() return highlights end }
    package.loaded["device_annotations"] = { getProvider = function() return provider end }
    local plugin = setmetatable({
        settings = { username = "reader", password = "app", sync_annotations = true },
        ui = { doc_settings = { readSetting = function() return nil end } },
        hasCurrentDocument = function() return true end,
        getDocumentDigest = function() return "digest" end,
        getCurrentDocumentFile = function() return "/books/b.epub" end,
        getLastProgress = function() return "page42" end,
        getLastPercent = function() return 0.36 end,
        readAnnotationWatermark = function() return {} end,
    }, { __index = AutoSync })
    plugin:recordOpenedPosition()
    plugin:recordOpenedAnnotations()
    return plugin
end

local function testAHighlightMadeWithoutTurningAPageIsSent()
    local highlights = { { annotation_id = "old", highlighted_text = "there before" } }
    local plugin = openBook(highlights)
    highlights[2] = { annotation_id = "new", highlighted_text = "broom" }
    local entry = plugin:captureOpenBook(true)
    assertEqual(entry ~= nil, true, "closing the book owes the server the new highlight")
    assertEqual(entry.annotations and #entry.annotations.list, 2, "the book's highlights are sent")
    assertEqual(entry.percentage, nil, "but not the position, which did not move")
end

local function testANoteWrittenWithoutTurningAPageIsSent()
    local highlights = { { annotation_id = "old", highlighted_text = "there before" } }
    local plugin = openBook(highlights)
    highlights[1] = { annotation_id = "old", highlighted_text = "there before", note_text = "why?" }
    local entry = plugin:captureOpenBook(true)
    assertEqual(entry and entry.annotations and #entry.annotations.list, 1, "the edited note is sent")
end

local function testABookOnlyGlancedAtSendsNothing()
    local plugin = openBook({ { annotation_id = "old", highlighted_text = "there before" } })
    assertEqual(plugin:captureOpenBook(true), nil, "opening and closing a book says nothing")
end

local function testRecapturingAnOpenPageDoesNotMakeItNewerReading()
    local plugin = openBook({})
    plugin.getLastProgress = function() return "page43" end
    plugin.getLastPercent = function() return 0.7223 end
    plugin.device_id = "this-kindle"

    local now = os.time()
    local remote = { percentage = 0.7362, timestamp = now - 20, observed_timestamp = now - 30, device = "Kobo" }
    local sent_at
    local client = {
        get_progress = function(_, _, _, _, _, _, callback)
            callback(true, remote)
        end,
        update_progress = function(_, _, _, _, _, _, _, _, callback, timestamp)
            sent_at = timestamp
            callback(true)
        end,
    }
    local function captureAndDeliver(explicit)
        local entry = plugin:captureOpenBook(false, explicit)
        local delivered
        sent_at = nil
        plugin:deliverPending(client, entry, function(ok) delivered = ok end)
        assertEqual(delivered, true, "the queue can settle")
        return sent_at
    end

    plugin:observePosition("page43", now - 60)
    remote.observed_timestamp = now + 120
    assertEqual(captureAndDeliver(true), now + 120, "a Push wins over a Kobo whose clock runs ahead")
    remote.observed_timestamp = now - 30
    assertEqual(captureAndDeliver(false), nil, "the Kobo read on after the last local page turn")
    plugin.getLastProgress = function() return "page44" end
    plugin:observePosition("page44", now - 10)
    assertEqual(captureAndDeliver(false), now - 10, "a later local page turn keeps its own timestamp")
    plugin.getLastProgress = function() return "page43" end
    plugin:observePosition("page43", now - 60)
    assert(captureAndDeliver(true) >= now, "an explicit push can choose the current page again")
end

local function testAutomaticDeliveryCooldown()
    local real_time = os.time
    local now, checks = 1000, 0
    local root = os.tmpname()
    os.remove(root)
    assert(os.execute("mkdir -p " .. root))
    package.loaded["datastorage"] = { getSettingsDir = function() return root end }
    package.loaded["ffi/sha2"] = { md5 = function(value) return value end }
    os.time = function() return now end
    local function instance(owner)
        return setmetatable({
            accountOwner = function() return owner end,
            collectDeliveries = function() checks = checks + 1 end,
        }, { __index = require("cwng_auto_sync") })
    end
    local reader = instance("first")
    local network = require("ui/network/manager")
    local connected = network.isConnected
    network.isConnected = function() return false end
    reader:checkDeliveriesIfDue()
    assertEqual(checks, 0, "a queued callback after disconnect skips the inventory")
    network.isConnected = connected
    reader:checkDeliveriesIfDue()
    assertEqual(checks, 1, "the first online check is still due")
    now = now + 299
    package.loaded["cwng_auto_sync"] = nil
    local browser = instance("first")
    browser:checkDeliveriesIfDue()
    assertEqual(checks, 1, "returning to the browser shares the reader's inventory check")
    now = now + 1
    browser:checkDeliveriesIfDue()
    assertEqual(checks, 2, "automatic delivery resumes at five minutes")
    instance("second"):checkDeliveriesIfDue()
    assertEqual(checks, 3, "a different account gets its own first check")
    now = 900
    browser:checkDeliveriesIfDue()
    assertEqual(checks, 4, "moving the clock back cannot suppress delivery")
    os.time = real_time
    os.remove(root .. "/cwngsync_delivery_first")
    os.remove(root .. "/cwngsync_delivery_second")
    os.remove(root)
end


local function testAPreviousConnectionCannotSettleTheNewAccountQueue()
    local storage = {}
    G_reader_settings = {
        readSetting = function(_, key) return storage[key] end,
        saveSetting = function(_, key, value) storage[key] = value end,
        flush = function() end,
    }
    local first_reply
    local first = {
        update_read_status = function(_, _, _, _, _, _, _, _, reply)
            first_reply = reply
        end,
    }
    local second = {
        update_read_status = function(_, _, _, _, _, _, _, _, reply)
            reply(true)
        end,
    }
    local plugin = setmetatable({
        settings = { server = "home", username = "reader", password = "local" },
        isConfigured = function() return true end,
        accountOwner = function(self) return self.settings.server .. "|" .. self.settings.username end,
        newSyncClient = function(self) return self.settings.server == "home" and first or second end,
        saveBookSetting = function() end,
    }, { __index = AutoSync })
    local function queue(status)
        plugin:writePending({ book = {
            seq = 1, owner = plugin:accountOwner(), status = status, book_id = 7,
        } })
    end
    queue("finished")
    plugin:flushPending()
    assert(first_reply, "first account's request was sent")
    plugin.settings = { server = "travel", username = "reader", password = "local" }
    queue("reading")
    first_reply(true)
    assertEqual(plugin:readPending().book and plugin:readPending().book.status, "reading",
        "the late response never acknowledges the current account's book")
    plugin:flushPending()
    assertEqual(plugin:readPending().book, nil, "the current account can flush without waiting")
    plugin.settings = { server = "home", username = "reader", password = "local" }
    assertEqual(plugin:readPending().book.status, "finished", "the previous account retains its queued change")
end

-- A reader whose queue goes through the real flush, against a server that
-- answers positions when told to and statuses with `status_answer`.
local function flushingReader()
    local storage, server = {}, { puts = {} }
    G_reader_settings = {
        readSetting = function(_, key) return storage[key] end,
        saveSetting = function(_, key, value) storage[key] = value end,
        flush = function() end,
    }
    local client = {
        get_progress = function(_, _, _, _, _, _, reply)
            if not server.hold then return reply(true, server.remote) end
            server.held = function(on_put)
                server.on_put = on_put or server.on_put
                reply(true, server.remote)
            end
        end,
        update_progress = function(_, _, _, _, progress, _, _, _, reply, read_at)
            server.puts[#server.puts + 1] = { progress = progress, read_at = read_at }
            if server.on_put then server.on_put() end
            reply(true, server.put_answer)
        end,
        update_read_status = function(_, _, _, _, _, _, _, _, reply) reply(server.status_answer == nil, nil, server.status_answer) end,
    }
    local plugin = setmetatable({
        settings = { server = "home", username = "reader", password = "app" },
        device_id = "me",
        isConfigured = function() return true end,
        accountOwner = function() return "home|reader" end,
        newSyncClient = function() return client end,
        saveBookSetting = function() end,
        bookIdFor = function() return 7 end,
        getDocumentDigest = function() return "book" end,
        getProgress = function() server.pulls = (server.pulls or 0) + 1 end,
    }, { __index = AutoSync })
    local function queue(entry)
        local waiting = plugin:readPending()
        entry.document, entry.owner, entry.percentage = "book", plugin:accountOwner(), 0.4
        require("cwng_pending").record(waiting, entry)
        plugin:writePending(waiting)
    end
    return plugin, server, queue
end

local function testWhatWentOutBeforeAFailureIsNotSentAgain()
    local plugin, server, queue = flushingReader()
    local now = os.time()
    server.status_answer = "HTTP 503"
    queue({ progress = "p40", status = "finished", captured_at = now, queued_at = now, explicit = true })
    local ok
    plugin:flushPending(function(sent) ok = sent end)
    assertEqual(ok, false, "the status did not go out")
    assertEqual(#server.puts, 1, "the position did")
    server.remote = { device_id = "kobo", percentage = 0.6, progress = "p60", observed_timestamp = now + 5 }
    plugin:flushPending()
    assertEqual(#server.puts, 1, "a retry must not push it over the Kobo's later reading")
    assertEqual(plugin:readPending().book.status, "finished", "the status still waits")
    plugin:pullAfterPush()
    assertEqual(server.pulls, 1, "and the Kobo's place can be fetched")
end

local function testAPushDuringAnotherDeliveryIsSentBeforeItSaysSo()
    local plugin, server, queue = flushingReader()
    local now = os.time()
    server.hold = true
    queue({ progress = "p40", captured_at = now - 60, queued_at = now - 60 })
    plugin:flushPending()
    queue({ progress = "p41", captured_at = now, queued_at = now, explicit = true })
    local pushed
    plugin:flushPending(function(ok) pushed = ok end)
    assertEqual(pushed, nil, "not reported while an earlier delivery runs")
    server.hold = false
    server.held()
    assertEqual(pushed, true, "reported once it went out")
    assertEqual(server.puts[#server.puts].progress, "p41", "the page Push was pressed on")
    assertEqual(plugin:readPending().book, nil, "nothing is left waiting")
end

-- Press Push (or Sync now) on `progress`, and tell what the reader hears.
local function press(plugin, progress, explicit, heard)
    plugin.hasCurrentDocument = function() return true end
    plugin.getLastProgress = function() return progress end
    plugin.getLastPercent = function() return 0.4 end
    plugin.getCurrentDocumentFile = function() return "/books/b.epub" end
    plugin.ui = { doc_settings = { readSetting = function() end } }
    plugin:queueOpenBook(false, function(ok, reason) heard[#heard + 1] = reason or ok end, explicit)
end

local function testAPushOvertakenByAnotherDeviceSaysSo()
    local plugin, server, queue = flushingReader()
    local heard, now = {}, os.time()
    package.loaded["json"].decode = function() return { accepted = false } end
    server.put_answer = '{"accepted": false}'
    local waiting = plugin:readPending()
    waiting.other = { document = "other", owner = plugin:accountOwner(), seq = 1, status = "finished" }
    plugin:writePending(waiting)
    press(plugin, "p40", true, heard)
    assertEqual(heard[1], "newer position", "the server kept another device's place")
    assertEqual(next(plugin:readPending()), nil, "and the rest of the queue still went out")

    -- Pressed while another delivery hangs for two minutes; the Kobo reads on.
    local real_time, clock = os.time, now
    os.time = function() return clock end
    server.put_answer, server.puts, server.hold = nil, {}, true
    queue({ progress = "p40", captured_at = now - 60, queued_at = now - 60 })
    plugin:flushPending()
    press(plugin, "p41", true, heard)
    clock, server.hold = now + 121, false
    server.remote = { device_id = "kobo", percentage = 0.6, progress = "p60", observed_timestamp = now + 100 }
    server.held()
    os.time = real_time
    assertEqual(#server.puts, 0, "the Kobo read on after the Push")
    assertEqual(heard[2], "newer position", "so it is not reported as pushed")
end

local function testAPushWaitingOnADeliveryThatFailsStillGoesOut()
    local plugin, server, queue = flushingReader()
    local heard, now = {}, os.time()
    server.hold, server.status_answer = true, "HTTP 503"
    queue({ progress = "p40", status = "finished", captured_at = now - 60, queued_at = now - 60 })
    plugin:flushPending()
    press(plugin, "p41", true, heard)
    server.hold = false
    server.held(function() if #server.puts > 1 then server.status_answer = nil end end)
    assertEqual(server.puts[#server.puts].progress, "p41", "the page Push was pressed on went out")
    assertEqual(heard[1], true, "and is reported by its own result")
end

local function testOnePushIsSentOnce()
    local plugin, server = flushingReader()
    local heard = {}
    server.hold = true
    press(plugin, "p40", true, heard)
    press(plugin, "p40", false, heard) -- Sync now, while the Push is going out
    server.hold = false
    server.held(function()
        server.remote = { device_id = "kobo", percentage = 0.6, progress = "p60", observed_timestamp = os.time() + 5 }
    end)
    assertEqual(#server.puts, 1, "the Kobo's later reading is not pushed over")
    assertEqual(#heard, 2, "both get an answer")
end

-- A reader on a device that switched Wi-Fi off while the page was being read.
-- connects: whether its network is in reach.
local function readerWithoutWifi(connects)
    local plugin, server = flushingReader()
    local network = package.loaded["ui/network/manager"]
    local device = package.loaded["device"]
    local wifi = { on = false, tries = 0 }
    local is_connected = network.isConnected
    network.isConnected = function() return wifi.on end
    network.goOnlineToRun = function(_, callback)
        if G_reader_settings:readSetting("wifi_enable_action") ~= "turn_on" then return false end
        wifi.tries, wifi.on = wifi.tries + 1, connects
        if connects then callback() end
        return connects
    end
    network.enableWifi = function(_, callback)
        wifi.tries, wifi.on = wifi.tries + 1, connects
        if connects then callback() end
    end
    G_reader_settings.delSetting = function(_, key) G_reader_settings:saveSetting(key, nil) end
    device.hasWifiToggle = function() return true end
    device.hasSeamlessWifiToggle = function() return not wifi.android end
    plugin.settings.wifi_to_send = true
    plugin.hasCurrentDocument = function() return true end
    plugin.getLastPercent = function() return 0.4 end
    plugin.getCurrentDocumentFile = function() return "/books/b.epub" end
    plugin.ui = { doc_settings = { readSetting = function() end } }
    local function turnTo(progress) plugin.getLastProgress = function() return progress end end
    turnTo("p40")
    plugin:recordOpenedPosition()
    return plugin, server, wifi, turnTo, function() network.isConnected = is_connected end
end

local function testTurningTheDeviceOffSendsThePlaceWhenWifiHadGone()
    local plugin, server, wifi, turnTo, restore = readerWithoutWifi(true)
    G_reader_settings:saveSetting("wifi_enable_action", "prompt")
    plugin:sendOpenBookOnClose()
    assertEqual(wifi.tries, 0, "a book only glanced at does not turn Wi-Fi on")
    turnTo("p41")
    plugin:sendOpenBookOnClose()
    assertEqual(server.puts[1] and server.puts[1].progress, "p41", "the last page is sent")
    assertEqual(G_reader_settings:readSetting("wifi_enable_action"), "prompt", "KOReader's own choice is kept")
    restore()
end

local function testWifiStaysOffUnlessTheReaderChoseIt()
    for _, why in ipairs({ "not chosen", "android" }) do
        local plugin, server, wifi, turnTo, restore = readerWithoutWifi(true)
        if why == "android" then wifi.android = true else plugin.settings.wifi_to_send = nil end
        turnTo("p41")
        plugin:sendOpenBookWhileReading()
        plugin:sendOpenBookOnClose()
        assertEqual(wifi.tries, 0, why)
        assertEqual(#server.puts, 0, why .. ": nothing is sent")
        assertEqual(plugin:readPending().book.progress, "p41", why .. ": the page waits")
        restore()
    end
end

local function testReadingOnReconnectsAndSends()
    local plugin, server, wifi, turnTo, restore = readerWithoutWifi(true)
    turnTo("p41")
    plugin:sendOpenBookWhileReading()
    wifi.on = false
    turnTo("p42")
    plugin:sendOpenBookWhileReading()
    assertEqual(#server.puts, 2, "both pages went out")
    assertEqual(server.puts[2].progress, "p42", "the newest last")
    restore()
end

local function testAwayFromTheNetworkItDoesNotTryOnEveryPage()
    local plugin, server, wifi, turnTo, restore = readerWithoutWifi(false)
    local real_time, clock = os.time, os.time()
    os.time = function() return clock end
    for page = 41, 45 do
        turnTo("p" .. page)
        plugin:sendOpenBookWhileReading()
    end
    plugin:sendOpenBookOnClose()
    assertEqual(wifi.tries, 1, "one try")
    clock = clock + 601
    plugin:sendOpenBookOnClose()
    assertEqual(wifi.tries, 2, "and another ten minutes later")
    assertEqual(#server.puts, 0, "nothing went out")
    os.time = real_time
    restore()
end

local function testKOReaderQuittingStillSendsTheOpenBook()
    local ui_manager = package.loaded["ui/uimanager"]
    local next_tick = ui_manager.nextTick
    for _, other in ipairs({ "a", "c", "other", "z" }) do
        local plugin, server, wifi, turnTo, restore = readerWithoutWifi(true)
        wifi.on = true
        local waiting = plugin:readPending()
        waiting[other] = { document = other, owner = plugin:accountOwner(), seq = 1, status = "finished" }
        plugin:writePending(waiting)
        turnTo("p41")
        ui_manager.nextTick = function() end -- quitting drops what is scheduled
        plugin:sendOpenBookOnClose()
        ui_manager.nextTick = next_tick
        assertEqual(server.puts[1] and server.puts[1].progress, "p41", "sent before the other book " .. other)
        package.loaded["cwng_auto_sync"].cancelPendingFlush(plugin)
        restore()
    end
end

testTurningTheDeviceOffSendsThePlaceWhenWifiHadGone()
testWifiStaysOffUnlessTheReaderChoseIt()
testReadingOnReconnectsAndSends()
testAwayFromTheNetworkItDoesNotTryOnEveryPage()
testKOReaderQuittingStillSendsTheOpenBook()
testWhatWentOutBeforeAFailureIsNotSentAgain()
testAPushDuringAnotherDeliveryIsSentBeforeItSaysSo()
testAPushOvertakenByAnotherDeviceSaysSo()
testAPushWaitingOnADeliveryThatFailsStillGoesOut()
testOnePushIsSentOnce()
testAPreviousConnectionCannotSettleTheNewAccountQueue()
testAutomaticDeliveryCooldown()
testAChangeTheServerWillNeverTakeIsLetGo()
testAChangeTheServerAsksToSendLaterIsKept()
testAQueuedHighlightSaysWhichDeviceMadeIt()
testAHighlightMadeWithoutTurningAPageIsSent()
testANoteWrittenWithoutTurningAPageIsSent()
testABookOnlyGlancedAtSendsNothing()
testRecapturingAnOpenPageDoesNotMakeItNewerReading()

print("cwng_auto_sync tests passed")
