-- #3210: with the server out of reach, every request of a sync waited for its
-- own timeout and KOReader stood still for 40 seconds at a time. Runs the real
-- CWNGSyncClient over a Spore stub whose server can be switched off.
package.path = "./?.lua;../?.lua;" .. package.path

local quiet = function() end
for name, stub in pairs({
    ["logger"] = { info = quiet, warn = quiet, dbg = quiet },
    ["ui/uimanager"] = { setInputTimeout = quiet },
    ["socketutil"] = { set_timeout = quiet, reset_timeout = quiet },
    ["cwng_l10n"] = function(text) return text end,
}) do package.loaded[name] = stub end

local clock, reachable, slow, requests, probes = 1000, true, false, 0, 0
os.time = function() return clock end
package.loaded["socket"] = { tcp = function()
    return { settimeout = quiet, close = quiet, connect = function(_, host, port)
        assert(host == "cwng.test" and port == 8083, "the probe goes to the server's own port")
        probes = probes + 1
        if reachable then return 1 end
        return nil, "timeout"
    end }
end }
package.loaded["Spore"] = { new_from_spec = function()
    return setmetatable({ enable = quiet, reset_middlewares = quiet }, { __index = function()
        return function()
            requests = requests + 1
            if not reachable or slow then error("common/Spore/Protocols.lua:85: timeout", 0) end
            return { status = 200, body = {} }
        end
    end })
end }

local client = require("CWNGSyncClient"):new{ service_url = "http://cwng.test:8083/kosync", service_spec = "api.json" }
local Reach = require("server_reach")

local function equal(actual, expected, message)
    if actual ~= expected then
        error(("%s\nexpected: %s\nactual: %s"):format(message, tostring(expected), tostring(actual)), 2)
    end
end

-- One automatic sync, as in the report. Returns how many calls succeeded and
-- how many requests and probes held the screen.
local function sync()
    requests, probes = 0, 0
    local good = 0
    local function done(ok) if ok then good = good + 1 end end
    done((client:authorize("me", "secret")))
    client:claim_deletion("me", "secret", "Kindle", "id", done)
    client:get_collections("me", "secret", "Kindle", "id", done)
    client:report_inventory("me", "secret", "Kindle", "id", {}, 1, 2, done)
    return good, requests, probes
end

local function expect(good, sent, probed, message)
    local g, s, p = sync()
    equal(g, good, message .. ": calls answered")
    equal(s, sent, message .. ": requests sent")
    equal(p, probed, message .. ": probes")
end

expect(4, 4, 0, "a reachable server")

reachable = false
expect(0, 1, 0, "the server goes away")
expect(0, 0, 0, "the next sync right after")
clock = clock + 6
expect(0, 0, 1, "after the first wait, only a short probe")
clock = clock + 6
expect(0, 0, 0, "the second wait is longer")

-- What the reader asked for goes ahead, and still stops after one probe.
Reach.tryNow()
expect(0, 0, 1, "asked for")

reachable = true
expect(0, 0, 0, "back, but still waiting")
clock = clock + 600
expect(4, 4, 1, "the server is back")
expect(4, 4, 0, "and nothing is held back any more")

-- A server that is there but slow keeps its chance every few seconds.
slow = true
for _ = 1, 8 do
    sync()
    clock = clock + 6
end
slow = false
expect(4, 4, 1, "a slow server is not shut out")

print("server_unreachable_test.lua: passed")
