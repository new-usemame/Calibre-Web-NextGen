package.path = table.concat({
    "./?.lua",
    "../?.lua",
    package.path,
}, ";")

-- What a failed sync call tells the user, and where.
--
-- #920: a KOReader delete showed "Server push failed" while the reporter's
-- server log recorded no push at all -- the request never left the device. The
-- error that would have named why was dropped twice over: it went to
-- `logger.dbg`, which KOReader suppresses unless debug logging is on, and the
-- callback was handed `res.body`, which is nil on a raise because `pcall`
-- returns the error rather than a response. So the one failure mode with no
-- server-side trace also had no device-side trace, and three diagnoses were
-- guessed instead of read.
--
-- These pin the contract that closes that: a failed call always reports a
-- reason, and always logs at a level the user actually gets.

local warnings = {}
local debugs = {}

package.preload["ui/uimanager"] = function()
    return { looper = nil, setInputTimeout = function() end }
end
package.preload["logger"] = function()
    return {
        warn = function(...) table.insert(warnings, { ... }) end,
        dbg = function(...) table.insert(debugs, { ... }) end,
        info = function() end,
        err = function() end,
    }
end
package.preload["gettext"] = function()
    return function(text) return text end
end
package.preload["socketutil"] = function()
    return { set_timeout = function() end, reset_timeout = function() end }
end

local CWNGSyncClient = require("CWNGSyncClient")

local function assertEqual(actual, expected, message)
    if actual ~= expected then
        error(string.format("%s\nexpected: %s\nactual: %s", message, tostring(expected), tostring(actual)), 2)
    end
end

local function assertTruthy(value, message)
    if not value then error(message, 2) end
end

local function testDescribeFailureNamesEveryShape()
    local describe = CWNGSyncClient.describeFailure
    -- lua-Spore raises a table; the transport raises a string. Both used to be
    -- flattened to nil.
    assertEqual(describe({ message = "connection refused" }), "connection refused",
        "table error: message is preferred")
    assertEqual(describe({ error = "bad_request" }), "bad_request",
        "table error: falls back to error")
    assertEqual(describe({ reason = "timeout" }), "timeout",
        "table error: falls back to reason")
    assertEqual(describe({ status = 503 }), "HTTP 503",
        "table error with only a status still names it")
    assertEqual(describe("api.json: missing required parameter"), "api.json: missing required parameter",
        "string error is passed through verbatim")
    -- The catch-all has to stay a sentence, never nil: an empty reason would
    -- put us straight back to a bare "Server push failed".
    assertEqual(describe(nil), "no response from server", "nil error still names something")
    assertEqual(describe(""), "no response from server", "empty error still names something")
    assertEqual(describe({}), "no response from server", "featureless table still names something")
end

local function testRaisedCallReportsAReasonAndWarns()
    warnings, debugs = {}, {}
    local seen
    CWNGSyncClient._reportOutcome(function(ok, body, reason)
        seen = { ok = ok, body = body, reason = reason }
    end, false, "attempt to index a nil value", "CWNGSyncClient:push_annotations")

    assertEqual(seen.ok, false, "a raise is not a success")
    -- The regression: this used to be nil, so the caller could only say
    -- "Server push failed" with nothing after the colon.
    assertEqual(seen.reason, "attempt to index a nil value", "the raise reason reaches the caller")
    assertEqual(#warnings, 1, "a failed call logs exactly once, at warn")
    assertEqual(#debugs, 0, "nothing is written at dbg, which users do not have on")
    assertTruthy(tostring(warnings[1][1]):find("push_annotations", 1, true),
        "the warning names which call failed")
end

local function testNon200ReportsItsStatus()
    warnings, debugs = {}, {}
    local seen
    CWNGSyncClient._reportOutcome(function(ok, body, reason)
        seen = { ok = ok, body = body, reason = reason }
    end, true, { status = 400, body = { error = "invalid_deleted" } }, "CWNGSyncClient:push_annotations")

    assertEqual(seen.ok, false, "400 is not a success")
    assertEqual(seen.reason, "HTTP 400", "a rejection reports its status")
    -- A call that reached the server keeps its body: the server names the field
    -- it objected to (#1101) and the caller may want it.
    assertEqual(seen.body.error, "invalid_deleted", "the server's own error survives")
    assertEqual(#warnings, 0, "a completed call is not a client-side fault")
end

local function testSuccessCarriesNoReason()
    warnings, debugs = {}, {}
    local seen
    CWNGSyncClient._reportOutcome(function(ok, body, reason)
        seen = { ok = ok, body = body, reason = reason }
    end, true, { status = 200, body = { created = 1 } }, "CWNGSyncClient:push_annotations")

    assertEqual(seen.ok, true, "200 is a success")
    assertEqual(seen.reason, nil, "a success has no reason, so callers can branch on it")
    assertEqual(seen.body.created, 1, "the response body is passed through")
    assertEqual(#warnings, 0, "a success logs nothing")
end

-- The server keeps every rejection funnelled through one `_reject` so the log
-- cannot regress to silence one branch at a time (#1101). The device half needs
-- the same guard: a new sync call that hand-rolls `logger.dbg` would be
-- invisible again, and only on that one path, which is the hardest kind of gap
-- to notice.
local function testNoSyncFailureIsWrittenAtDbg()
    local source = io.open("../CWNGSyncClient.lua", "r")
    assertTruthy(source, "CWNGSyncClient.lua is readable from the tests directory")
    local text = source:read("*a")
    source:close()

    -- The call form, not the bare name: the comment above `describeFailure`
    -- explains what dbg used to cost us and must stay quotable.
    assertEqual(text:find("logger.dbg(", 1, true), nil,
        "no failure path may log at dbg -- KOReader suppresses it unless the user "
        .. "enabled debug logging, which is how #920 lost its only device-side trace")
    assertTruthy(text:find("logger.warn(", 1, true), "failures are logged at warn")
end

local function testADownloadSaysWhetherTheServerAnswered()
    -- A book the server refuses must not look like a server that is gone:
    -- the library stops a sync only for the second.
    local answer
    package.loaded["socket.http"] = { request = function() return answer() end }
    package.loaded["socket"] = { skip = function(n, ...) return select(n + 1, ...) end }
    package.loaded["ltn12"] = { sink = { file = function(handle) return handle end } }
    package.loaded["mime"] = { b64 = function(text) return text end }
    local path = os.tmpname()
    local function download()
        local ok, _, _, reason, status = CWNGSyncClient.download_file({ service_url = "http://books" },
            "reader", "secret", "Kindle", "device", "/syncs/library/books/7/placeholder", path, { 1, 1 })
        return ok, reason, status
    end
    answer = function() return 1, 404, {}, "HTTP/1.1 404 NOT FOUND" end
    local ok, reason, status = download()
    assertEqual(ok, false, "a refusal is a failure")
    assertEqual(status, 404, "that carries the server's status")
    answer = function() return nil, "timeout" end
    ok, reason, status = download()
    assertEqual(ok, false, "no answer is a failure")
    assertEqual(status, nil, "that carries no status")
    assertTruthy(reason, "but still a reason")
    os.remove(path)
end

local function testFailuresReadAsPlainWordsOnScreen()
    local plain = CWNGSyncClient.plainReason
    assertEqual(plain("common/Spore/Protocols.lua:85: timeout"), "the server took too long to answer",
        "a transport timeout, as KOReader 2026.07 raises it on a Kindle")
    assertEqual(plain("connection refused"), "nothing answered at that address", "nothing listening")
    assertEqual(plain("host not found"), "that address could not be found", "a mistyped name")
    assertEqual(plain("405 not expected"), "the server answered with error 405", "lua-Spore's unexpected status")
    assertEqual(plain("HTTP 503"), "the server answered with error 503", "a status the spec allows")
    assertEqual(plain(nil), "no response from server", "nothing to go on")
    assertEqual(plain("common/Spore/Protocols.lua:85: wantread"), "that address does not answer over https",
        "https sent to a plain http port, as seen on a Kindle")
    assertEqual(plain("checksum mismatch"), "checksum mismatch", "anything else is shown as it is")
    assertEqual(plain("common/Spore/Protocols.lua:85: closed"), "closed",
        "without the place in KOReader's code it was raised")
    assertEqual(CWNGSyncClient.statusOf("405 not expected"), 405, "status from lua-Spore's shape")
    assertEqual(CWNGSyncClient.statusOf("HTTP 409"), 409, "status from finish()'s shape")
    assertEqual(CWNGSyncClient.statusOf("common/Spore/Protocols.lua:85: timeout"), nil, "no status")
end

local function testTheLibraryListWaitsAsLongAsItIsTold()
    -- #2329: an automatic library sync gives each page a short limit so a weak
    -- network cannot hold KOReader's screen for half a minute per page.
    local socketutil = require("socketutil")
    local set = {}
    local original = socketutil.set_timeout
    socketutil.set_timeout = function(_, block, total) set[#set + 1] = { block, total } end
    local spore = {
        reset_middlewares = function() end,
        enable = function() end,
        get_library = function() return { status = 200, body = { books = {} } } end,
    }
    local answered
    local function list(timeouts)
        set, answered = {}, nil
        CWNGSyncClient.get_library({ client = spore }, "reader", "secret", "Kindle", "device",
            nil, nil, 50, timeouts, function(ok) answered = ok end)
    end
    list({ 3, 6 })
    assertEqual(answered, true, "the list still arrives")
    assertEqual(set[1] and set[1][1], 3, "the connect limit it was given is used")
    assertEqual(set[1] and set[1][2], 6, "and the total limit")
    list(nil)
    assertEqual(set[1] and set[1][2], 30, "without one, the list keeps its long limit")
    socketutil.set_timeout = original
end

local function testDescriptionTransport()
    local manager = require("ui/uimanager")
    local children, async, total = 0, 0
    package.loaded["ui/trapper"] = {
        wrap = function(_, fn) fn() end,
        dismissableRunInSubprocess = function(_, fn)
            children = children + 1
            return true, fn()
        end,
    }
    require("socketutil").set_timeout = function(_, _, seconds) total = seconds end
    local spore = {
        reset_middlewares = function() end,
        enable = function(_, name)
            if name == "AsyncHTTP" then async = async + 1 end
        end,
        get_book_description = function(_, args)
            return { status = 200, body = { description = "Book " .. args.book_id } }
        end,
    }
    for _, turbo in ipairs({ false, true }) do
        manager.looper = turbo
        local answer
        CWNGSyncClient.get_book_description({ client = spore }, "reader", "secret",
            "Kindle", "device", 42, function(ok, body) answer = ok and body.description end)
        assertEqual(answer, "Book 42", "description reaches caller")
        assertEqual(total, 3, "short socket timeout")
    end
    assertEqual(children, 1, "no blocking request on UI thread without Turbo")
    assertEqual(async, 1, "Turbo uses AsyncHTTP")
end

local function testARefusedSignInIsReportedToThePlugin()
    local told = 0
    CWNGSyncClient.on_sign_in_refused = function() told = told + 1 end
    CWNGSyncClient._reportOutcome(function() end, true, { status = 401 }, "test")
    assertEqual(told, 1, "HTTP 401")
    CWNGSyncClient._reportOutcome(function() end, false, "401 not expected", "test")
    assertEqual(told, 2, "a 401 the spec does not list")
    CWNGSyncClient._reportOutcome(function() end, true, { status = 503 }, "test")
    CWNGSyncClient._reportOutcome(function() end, false, "timeout", "test")
    CWNGSyncClient._reportOutcome(function() end, true, { status = 401 }, "test", true)
    assertEqual(told, 2, "other failures, and one on the way to sleep, say nothing")
    CWNGSyncClient.on_sign_in_refused = nil
end

testARefusedSignInIsReportedToThePlugin()
testDescriptionTransport()

testDescribeFailureNamesEveryShape()
testADownloadSaysWhetherTheServerAnswered()
testNoSyncFailureIsWrittenAtDbg()
testRaisedCallReportsAReasonAndWarns()
testNon200ReportsItsStatus()
testSuccessCarriesNoReason()
testFailuresReadAsPlainWordsOnScreen()
testTheLibraryListWaitsAsLongAsItIsTold()

print("sync_client outcome-reporting tests passed")
