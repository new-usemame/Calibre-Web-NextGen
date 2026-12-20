--[[
Keeps the reader usable while the server can't be reached (#3210).

Every request holds the screen until it is answered or times out, and one sync
is several requests. So after a request gets no answer, the rest are refused at
once for a while. The next one then only goes out if the server's port opens
within two seconds. The wait grows while that keeps failing.

Something the reader asked for calls tryNow() first and is never held back.
]]

local logger = require("logger")

local Reach = {}

-- The first wait is short: right after waking, Wi-Fi is often still coming
-- back, and the place read elsewhere is asked for again within 45 seconds.
local WAITS = { 5, 15, 60, 300, 600 }
local CONNECT_SECONDS = 2

local PHRASES = { "timeout", "timed out", "refused", "unreachable", "no route", "host not found",
    "name or service", "temporary failure in name", "host is down" }

local servers = {}

Reach.REFUSED = "the server did not answer a moment ago"

local function noAnswer(reason)
    if type(reason) ~= "string" then return false end
    local lower = reason:lower()
    for _, phrase in ipairs(PHRASES) do
        if lower:find(phrase, 1, true) then return true end
    end
    return false
end

local function wait(server)
    server.failures = math.min(server.failures + 1, #WAITS)
    server.since, server.seconds = os.time(), WAITS[server.failures]
end

-- Whether the port opens. True when that can't be told from here: through a
-- proxy only the request itself shows it.
local function portOpens(url)
    if G_reader_settings and G_reader_settings:readSetting("http_proxy_enabled") then return true end
    local scheme, rest = url:match("^(%a+)://([^/]+)")
    if not rest then return true end
    rest = rest:gsub("^.*@", "")
    local host = rest:match("^%[(.-)%]") or rest:match("^([^:]+)")
    local port = tonumber(rest:match(":(%d+)$")) or (scheme:lower() == "https" and 443 or 80)
    local loaded, socket = pcall(require, "socket")
    if not loaded or not host then return true end
    -- IPv6 names need the family LuaSocket picks by itself only in connect().
    local tcp = host:find(":", 1, true) and socket.tcp6 or socket.tcp
    local connection = tcp and tcp()
    if not connection then return true end
    connection:settimeout(CONNECT_SECONDS)
    local opened = connection:connect(host, port)
    connection:close()
    return opened ~= nil
end

-- Raises when a request should not go out.
local function check(url)
    local server = servers[url]
    if not server then return end
    local passed = os.time() - server.since
    -- A clock set back must not stretch the wait.
    if passed >= 0 and passed < server.seconds then error(Reach.REFUSED, 0) end
    if portOpens(url) then
        -- It is there, so a request that fails now is a slow answer.
        server.failures = 0
        return
    end
    wait(server)
    logger.info("CWNGSync: the server can't be reached, waiting", server.seconds, "seconds")
    error(Reach.REFUSED, 0)
end

local function note(url, answered, reason)
    if answered then
        servers[url] = nil
        return
    end
    if type(reason) == "table" then reason = reason.message or reason.error or reason.reason end
    if noAnswer(reason) then
        servers[url] = servers[url] or { failures = 0 }
        wait(servers[url])
    end
end

local SETTINGS = { reset_middlewares = true, enable = true, enable_if = true }

-- The same Spore client, with every request to the server checked first.
function Reach.guard(client, url)
    return setmetatable({}, { __index = function(_, name)
        local method = client[name]
        if type(method) ~= "function" then return method end
        return function(_, ...)
            if SETTINGS[name] then return method(client, ...) end
            check(url)
            local ok, result = pcall(method, client, ...)
            note(url, ok, result)
            if not ok then error(result, 0) end
            return result
        end
    end })
end

-- The reader asked, or the network changed: don't hold the next request back.
function Reach.tryNow()
    for _, server in pairs(servers) do server.seconds = 0 end
end

return Reach
