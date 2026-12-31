-- Behavioural coverage for #2380: a pull must not refuse the server's
-- position just because this device was the last one to push it.
--
-- The reporter wiped KOReader's history on a Kobo, opened the book at 0% and
-- chose "Pull progress from other devices". The server still held the
-- Kobo's own 40% push, and the plugin answered "Latest progress is coming
-- from this device" and left the reader at the front of the book. The same
-- device_id is only proof the position is stale when the device still has a
-- position of its own; after a wipe it is the only copy of where they were.
--
-- Like document_digest_test.lua, this slices the real CWNGSync:getProgress
-- out of main.lua and runs it against stubs, so the decision under test is
-- the shipped one, not a restatement of it.

package.path = table.concat({
    "./?.lua",
    "../?.lua",
    package.path,
}, ";")

local SyncLogic = require("sync_logic")

local function assertEqual(actual, expected, message)
    if actual ~= expected then
        error(string.format("%s\nexpected: %s\nactual: %s", message, tostring(expected), tostring(actual)), 2)
    end
end

local function loadGetProgress(env)
    local main_path = assert(package.searchpath("main", package.path),
        "cannot locate main.lua via package.path")
    local f = assert(io.open(main_path, "r"), "cannot read " .. main_path)
    local source = f:read("*a")
    f:close()

    local header = "function CWNGSync:getProgress(ensure_networking, interactive, patient)"
    local start = source:find(header, 1, true)
    assert(start, "getProgress not found in main.lua")
    local stop = source:find("\nend\n", start, true)
    assert(stop, "getProgress is unterminated")

    local chunk = "local CWNGSync = {}\n" .. source:sub(start, stop + 4) .. "\nreturn CWNGSync\n"
    local loaded, err = load(chunk, "getProgress", "t", env)
    assert(loaded, "getProgress failed to parse: " .. tostring(err))
    return loaded()
end

local THIS_MODEL, THIS_ID = "Kobo_spaBW", "kobo-device-id"

-- The shipped "Sync now", with nothing queued and no library to sync.
local function pressSyncNow(plugin)
    local function quiet() end
    for name, stub in pairs({
        ["device"] = {}, ["docsettings"] = {}, ["json"] = {},
        ["ui/network/manager"] = { runWhenConnected = function(_, f) f() end },
        ["ui/uimanager"] = { show = quiet },
        ["ui/widget/infomessage"] = { new = function(_, o) return o end },
        ["ffi/util"] = { template = function(s) return s end },
        ["cwng_l10n"] = function(s) return s end,
        ["CWNGSyncClient"] = { plainReason = function(reason) return reason end },
        ["logger"] = { info = quiet, warn = quiet, dbg = quiet },
    }) do package.loaded[name] = stub end
    plugin.isConfigured = function() return true end
    plugin.libraryEnabled = function() return false end
    for _, name in ipairs({ "syncSleepScreen", "syncDeviceCapabilities", "collectDeliveries" }) do
        plugin[name] = quiet
    end
    plugin.queueOpenBook = function(_, _, done)
        if plugin.unsent then done(false, "HTTP 503") else done(true) end
    end
    plugin.readPending = function() return { digest = plugin.unsent } end
    plugin.pullAfterPush = require("cwng_auto_sync").pullAfterPush
    require("cwng_auto_sync").syncEverythingNow(plugin)
end

-- One pull of an open book. `remote` is the server's body; `local_percent`
-- is where the open book currently is (0-1, KOReader's rounding).
local function pull(opts)
    local seen = { messages = {}, synced_to = nil, confirms = 0 }
    local env = {
        pcall = pcall, type = type, tonumber = tonumber, require = function(name)
            if name == "CWNGSyncClient" then
                local Client = {
                    get_progress = function(_, _, _, _, device, device_id, callback) callback(true, opts.remote) end,
                }
                Client.new = function(_, o) return setmetatable(o, { __index = Client }) end
                return Client
            end
            error("unexpected require " .. name)
        end,
        logger = { dbg = function() end, warn = function() end },
        _ = function(s) return s end,
        T = function(s) return s end,
        Json = { decode = function() error("no json expected") end },
        Math = {
            roundPercent = function(p) return math.floor(p * 10000 + 0.5) / 10000 end,
            round = function(p) return math.floor(p + 0.5) end,
        },
        SyncLogic = SyncLogic,
        Device = { model = THIS_MODEL },
        NetworkMgr = { willRerunWhenOnline = function() return false end },
        Reach = { tryNow = function() end },
        UIManager = {
            getElapsedTimeSinceBoot = function() return 1000 end,
            show = function(_, widget)
                if widget.ok_callback then
                    seen.confirms = seen.confirms + 1
                    widget.ok_callback()
                else
                    table.insert(seen.messages, widget.text)
                end
            end,
        },
        InfoMessage = { new = function(_, o) return o end },
        ConfirmBox = { new = function(_, o) return o end },
        showSyncError = function() table.insert(seen.messages, "sync error") end,
        showSyncedMessage = function() table.insert(seen.messages, "synced") end,
        promptLogin = function() end,
        ensureServerConfigured = function() return true end,
        API_CALL_DEBOUNCE_DELAY = 25,
        SYNC_STRATEGY = { PROMPT = 1, SILENT = 2, DISABLE = 3 },
        table = table,
        setmetatable = setmetatable,
    }
    local CWNGSync = loadGetProgress(env)
    local plugin = setmetatable({
        settings = {
            username = "u", password = "p", server = "http://cwng",
            sync_forward = env.SYNC_STRATEGY.PROMPT, sync_backward = env.SYNC_STRATEGY.DISABLE,
        },
        device_id = THIS_ID,
        pull_timestamp = opts.pull_timestamp or 0,
        unsent = opts.unsent,
        last_page_turn_timestamp = 0,
        path = ".",
        hasCurrentDocument = function() return true end,
        getCurrentDocumentFile = function() return "/mnt/onboard/book.epub" end,
        getDocumentDigest = function() return "digest" end,
        getLastPercent = function() return opts.local_percent end,
        getLastProgress = function() return opts.local_progress end,
        placeAnswered = function() end,
        openBookHasOwnPlace = function() return not opts.first_page end,
        startedAt = function(_, _, progress) return progress == opts.started_at end,
        syncToProgress = function(_, remote) seen.synced_to = remote end,
    }, { __index = CWNGSync })
    if opts.sync_now then
        pressSyncNow(plugin)
    else
        plugin:getProgress(false, opts.interactive)
    end
    return seen
end

local function ownPush(percentage, progress)
    return {
        device = THIS_MODEL, device_id = THIS_ID,
        percentage = percentage, progress = progress, timestamp = 10,
    }
end

-- The report, exactly: history wiped, manual pull.
local function testManualPullAfterWipeRestoresOwnPosition()
    local seen = pull({
        interactive = true, local_percent = 0.0033, first_page = true, local_progress = "/body/DocFragment[1].0",
        remote = ownPush(0.4, "/body/DocFragment[9].0"),
    })
    assert(seen.synced_to, "a manual pull after a wipe must move to the server's position; got: "
        .. table.concat(seen.messages, " | "))
    assertEqual(seen.confirms, 0, "with nothing local to lose it applies without asking")
    assertEqual(seen.synced_to.progress, "/body/DocFragment[9].0", "moves to the stored locator")
end

-- A manual pull is the user asking for the server's position. If this
-- device's own push differs from where the book is open, it is offered
-- rather than refused -- but asked, since the reader has usually moved on.
local function testManualPullHonoursOwnDifferingPosition()
    local seen = pull({
        interactive = true, local_percent = 0.1, local_progress = "/body/DocFragment[2].0",
        remote = ownPush(0.4, "/body/DocFragment[9].0"),
    })
    assertEqual(seen.confirms, 1, "going back to its own earlier position is confirmed first")
    assert(seen.synced_to, "an explicit pull must apply a differing position once confirmed")
end

-- Matching position: still reported as already in sync, not re-applied.
local function testManualPullAtSamePositionIsAlreadySynced()
    local seen = pull({
        interactive = true, local_percent = 0.4, local_progress = "/body/DocFragment[9].0",
        remote = ownPush(0.4, "/body/DocFragment[9].0"),
    })
    assertEqual(seen.synced_to, nil, "nothing to apply")
    assertEqual(seen.messages[1], "The progress has already been synchronized.", "says so")
end

-- Opening a wiped book with automatic sync on: the device has no position
-- of its own, so its earlier push is the only record. It goes through the
-- normal forward-sync strategy (a prompt here) instead of being dropped.
local function testAutomaticPullAfterWipeOffersOwnPosition()
    local seen = pull({
        interactive = false, local_percent = 0.0033, first_page = true, local_progress = "/body/DocFragment[1].0",
        remote = ownPush(0.4, "/body/DocFragment[9].0"),
    })
    assertEqual(seen.confirms, 1, "asks before moving, per the forward-sync setting")
    assert(seen.synced_to, "and moves once confirmed")
end

-- What the same-device rule exists for: this device has read further than
-- its last push reached the server (offline, or the push still queued).
-- Opening the book must not drag it back to its own stale position.
local function testAutomaticPullKeepsUnpushedLocalReading()
    local seen = pull({
        interactive = false, local_percent = 0.6, local_progress = "/body/DocFragment[12].0",
        remote = ownPush(0.4, "/body/DocFragment[9].0"),
    })
    assertEqual(seen.synced_to, nil, "own stale push must not move the reader")
    assertEqual(seen.confirms, 0, "and must not even ask")
end

-- Another device's position is untouched by this change.
local function testOtherDeviceStillApplies()
    local body = ownPush(0.4, "/body/DocFragment[9].0")
    body.device_id = "phone-id"
    body.device = "Pixel"
    local seen = pull({
        interactive = true, local_percent = 0.6, local_progress = "/body/DocFragment[12].0",
        remote = body,
    })
    assert(seen.synced_to, "another device's position applies on a manual pull")
end

-- The place a new copy was just started at (#2501) is not offered again,
-- though other fonts can make its percentage differ a little.
local function testNoQuestionAboutThePlaceANewCopyWasGiven()
    local body = ownPush(0.4, "/body/DocFragment[9].0")
    body.device_id = "phone-id"
    local opts = { interactive = false, local_percent = 0.39, local_progress = "/body/DocFragment[9].1",
        remote = body, started_at = "/body/DocFragment[9].0" }
    assertEqual(pull(opts).confirms, 0, "already there")
    opts.started_at = nil
    assertEqual(pull(opts).confirms, 1, "any other place is offered")
end

local function testPolicy()
    local own = ownPush(0.4, "x")
    local ignore = SyncLogic.shouldIgnoreOwnRemoteProgress
    assertEqual(ignore(own, THIS_MODEL, THIS_ID, false, true), true, "own push, local reading: ignore")
    assertEqual(ignore(own, THIS_MODEL, THIS_ID, false, false), false, "own push, not read here: use it")
    assertEqual(ignore(own, THIS_MODEL, THIS_ID, true, true), false, "explicit pull: never ignored")
    assertEqual(ignore(own, "Other", THIS_ID, false, true), false, "another device is never ignored")
end

-- #324: opening the book pulls too, so "Sync now" a few seconds later found
-- the automatic pull's cooldown and left the old page on screen.
local function testSyncNowPullsRightAfterAnAutomaticPull()
    local elsewhere = { device = "Other", device_id = "other", percentage = 0.62,
        progress = "/body/DocFragment[7].0", timestamp = 10 }
    local opts = { local_percent = 0.3, local_progress = "/body/DocFragment[4].0",
        remote = elsewhere, pull_timestamp = 990 }
    assertEqual(pull(opts).synced_to, nil, "an automatic pull waits out the cooldown")
    opts.sync_now = true
    local moved = pull(opts).synced_to
    assert(moved, "Sync now fetches the place read on the other device")
    assertEqual(moved.progress, "/body/DocFragment[7].0", "and goes there")
end

-- The reader went back on purpose and the server could not take it: the
-- further place it still holds is the older one.
local function testSyncNowKeepsAPlaceItCouldNotSend()
    local opts = { local_percent = 0.3, local_progress = "/body/DocFragment[4].0", sync_now = true,
        remote = { device = "Other", device_id = "other", percentage = 0.62,
            progress = "/body/DocFragment[7].0", timestamp = 10 },
        unsent = { progress = "/body/DocFragment[4].0", percentage = 0.3 } }
    local seen = pull(opts)
    assertEqual(seen.synced_to, nil, "the book stays where the reader put it")
    assertEqual(seen.confirms, 0, "and nothing offers the older place")
    opts.unsent = { status = "finished" }
    assert(pull(opts).synced_to, "an unsent read status does not hold the pull back")
end

testSyncNowPullsRightAfterAnAutomaticPull()
testSyncNowKeepsAPlaceItCouldNotSend()
testManualPullAfterWipeRestoresOwnPosition()
testManualPullHonoursOwnDifferingPosition()
testManualPullAtSamePositionIsAlreadySynced()
testAutomaticPullAfterWipeOffersOwnPosition()
testAutomaticPullKeepsUnpushedLocalReading()
testOtherDeviceStillApplies()
testNoQuestionAboutThePlaceANewCopyWasGiven()
testPolicy()

print("same_device_pull tests passed")
