local Reach = require("server_reach")
local UIManager = require("ui/uimanager")
local logger = require("logger")
local socketutil = require("socketutil")
local _ = require("cwng_l10n")

-- Push/Pull
local PROGRESS_TIMEOUTS = { 2,  5 }
-- A push or pull the reader tapped themselves waits long enough for a small
-- home server (Raspberry Pi, NAS) after a cold start or busy disk (#2795).
-- Background syncs and suspend keep PROGRESS_TIMEOUTS so they never freeze
-- the device (#2329).
local INTERACTIVE_PROGRESS_TIMEOUTS = { 10, 30 }
-- Authentication
local AUTH_TIMEOUTS     = { 5, 10 }
-- Annotations: payloads can be larger than a progress ping, so allow longer.
local ANNOTATION_TIMEOUTS = { 5, 15 }
-- A full library observation hashes local files before this call; the wire
-- payload itself can also be larger than progress or annotation traffic.
local INVENTORY_TIMEOUTS = { 10, 30 }

-- The plugin sets plugin_version and on_sign_in_refused when it starts.
local CWNGSyncClient = {
    service_spec = nil,
    service_url = nil,
    PROGRESS_TIMEOUTS = PROGRESS_TIMEOUTS,
    INTERACTIVE_PROGRESS_TIMEOUTS = INTERACTIVE_PROGRESS_TIMEOUTS,
}

-- Turn whatever a failed call produced into one line a user can read off the
-- screen or find in crash.log.
--
-- Two shapes arrive here. A call that reached the server returns a response, so
-- the useful fact is its status. A call that never got that far raises, and
-- `pcall` hands back the error itself -- a string from the transport, or a table
-- from lua-Spore.
--
-- This exists because both used to be thrown away. The failure was logged with
-- `logger.dbg`, which KOReader suppresses unless the user has switched on debug
-- logging, and the callback was handed `res.body` -- always nil on a raise,
-- since the error is not a response. A push that never reached the server
-- therefore left no trace on the device and none in the server log either, and
-- "Server push failed" was the whole of what anyone could report. #920 survived
-- three wrong diagnoses that way; the server's half of the same gap was closed
-- in #1101, and this is the device's half.
local function describeFailure(err)
    if type(err) == "table" then
        local detail = err.message or err.error or err.reason
        if detail then return tostring(detail) end
        if err.status then return "HTTP " .. tostring(err.status) end
    elseif type(err) == "string" and err ~= "" then
        return err
    end
    return "no response from server"
end

CWNGSyncClient.describeFailure = describeFailure

-- The HTTP status inside a reason, in either shape it arrives: "HTTP 409" from
-- finish(), or "405 not expected" when lua-Spore meets a status the spec omits.
function CWNGSyncClient.statusOf(reason)
    if type(reason) ~= "string" then return nil end
    return tonumber(reason:match("^HTTP (%d%d%d)$") or reason:match("^(%d%d%d) not expected"))
end

-- The same reason in words for the screen. crash.log keeps the exact text.
-- The secure connection failed because the other end does not speak TLS:
-- an https request sent to a plain http port. LuaSec says "wantread" when the
-- reply to its hello never parses as a handshake.
function CWNGSyncClient.notHttps(reason)
    local lower = type(reason) == "string" and reason:lower() or ""
    return lower:find("wantread", 1, true) ~= nil or lower:find("wantwrite", 1, true) ~= nil
        or lower:find("wrong version number", 1, true) ~= nil or lower:find("unknown protocol", 1, true) ~= nil
end

function CWNGSyncClient.plainReason(reason)
    if type(reason) ~= "string" or reason == "" then return _("no response from server") end
    local lower = reason:lower()
    if lower:find("timeout", 1, true) or lower:find("timed out", 1, true) then
        return _("the server took too long to answer")
    elseif CWNGSyncClient.notHttps(reason) then
        return _("that address does not answer over https")
    elseif lower:find("refused", 1, true) then
        return _("nothing answered at that address")
    elseif lower:find("host not found", 1, true) or lower:find("name or service", 1, true) then
        return _("that address could not be found")
    elseif lower:find("unreachable", 1, true) or lower:find("no route", 1, true) then
        return _("this device could not reach that address")
    end
    local status = CWNGSyncClient.statusOf(reason)
    if status == 401 then
        return _("the server did not accept this device's sign-in")
    elseif status then
        return (_("the server answered with error %1"):gsub("%%1", tostring(status)))
    end
    -- Where in KOReader's code it was raised means nothing to a reader.
    return (reason:gsub("^[^%s:]+%.lua:%d+:%s*", ""))
end


-- A 401 doesn't pass by itself, and until the device connects again nothing
-- syncs, so the plugin tells the reader (#2693). Not from an inline call: the
-- device is going to sleep, and the next call says the same.
local function noteRefusal(reason, inline)
    if not inline and CWNGSyncClient.statusOf(reason) == 401 and CWNGSyncClient.on_sign_in_refused then
        CWNGSyncClient.on_sign_in_refused()
    end
end

-- Report a completed call. `reason` is nil when it succeeded, and otherwise
-- names why, so callers never have to guess from a bare boolean.
local function finish(callback, ok, res, label, inline)
    if ok then
        local succeeded = res.status == 200
        -- Not `succeeded and nil or ...`: that idiom cannot yield nil, so a
        -- success would carry the reason "HTTP 200" and callers branching on
        -- `reason` would treat every sync as failed.
        local reason
        if not succeeded then reason = "HTTP " .. tostring(res.status) end
        noteRefusal(reason, inline)
        callback(succeeded, res.body, reason)
    else
        -- The projection, not the raw error. Raising this from dbg to warn puts
        -- it in crash.log, which is the file users paste into issue threads, so
        -- what goes in is kept to the message/status rather than whatever object
        -- the transport happened to raise.
        logger.warn(label .. " failure:", describeFailure(res))
        noteRefusal(describeFailure(res), inline)
        callback(false, nil, describeFailure(res))
    end
end

-- Exposed for the offline tests: every sync call funnels its outcome through
-- here, and the contract (a reason whenever ok is false) is what stops a
-- failure going unreported again.
CWNGSyncClient._reportOutcome = finish

function CWNGSyncClient:new(o)
    if o == nil then o = {} end
    setmetatable(o, self)
    self.__index = self
    if o.init then o:init() end
    return o
end

function CWNGSyncClient:init()
    local Spore = require("Spore")
    self.client = Reach.guard(Spore.new_from_spec(self.service_spec, {
        base_url = self.service_url,
    }), self.service_url)
    package.loaded["Spore.Middleware.GinClient"] = {}
    require("Spore.Middleware.GinClient").call = function(_, req)
        req.headers["accept"] = "application/vnd.koreader.v1+json"
    end
    package.loaded["Spore.Middleware.CWNGSyncAuth"] = {}
    require("Spore.Middleware.CWNGSyncAuth").call = function(args, req)
        -- Use HTTP Basic Authentication
        local credentials = args.username .. ":" .. args.password
        -- Base64 encode the credentials (compatible implementation)
        local base64_chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
        local function base64_encode(data)
            local encoded = ""
            local i = 1
            while i <= #data do
                local a = string.byte(data, i) or 0
                local b = string.byte(data, i + 1) or 0
                local c = string.byte(data, i + 2) or 0

                -- Use bit operations compatible with Lua 5.1+
                local bitmap = a * 65536 + b * 256 + c

                -- Extract 6-bit chunks
                local c1 = math.floor(bitmap / 262144) % 64  -- bits 18-23
                local c2 = math.floor(bitmap / 4096) % 64    -- bits 12-17
                local c3 = math.floor(bitmap / 64) % 64      -- bits 6-11
                local c4 = bitmap % 64                       -- bits 0-5

                encoded = encoded .. string.sub(base64_chars, c1 + 1, c1 + 1)
                encoded = encoded .. string.sub(base64_chars, c2 + 1, c2 + 1)

                if i + 1 <= #data then
                    encoded = encoded .. string.sub(base64_chars, c3 + 1, c3 + 1)
                else
                    encoded = encoded .. "="
                end

                if i + 2 <= #data then
                    encoded = encoded .. string.sub(base64_chars, c4 + 1, c4 + 1)
                else
                    encoded = encoded .. "="
                end

                i = i + 3
            end
            return encoded
        end

        local base64_credentials = base64_encode(credentials)
        req.headers["Authorization"] = "Basic " .. base64_credentials
    end
    package.loaded["Spore.Middleware.CWNGDeviceHeaders"] = {}
    require("Spore.Middleware.CWNGDeviceHeaders").call = function(args, req)
        -- GET calls carry no body, so device identity rides in headers, the
        -- same ones the delivery download already sends.
        if args.device_id then req.headers["X-CWNG-Device-ID"] = args.device_id end
        if args.device then req.headers["X-CWNG-Device-Name"] = args.device end
        -- Older plugins send the two above for the library but not when they
        -- ask for a place, so the version is what tells the server that
        -- "Share my place" works here before a first place is sent.
        req.headers["X-CWNG-Plugin-Version"] = CWNGSyncClient.plugin_version
    end
    package.loaded["Spore.Middleware.AsyncHTTP"] = {}
    require("Spore.Middleware.AsyncHTTP").call = function(args, req)
        -- disable async http if Turbo looper is missing
        if not UIManager.looper then return end
        req:finalize()
        local result
        require("httpclient"):new():request({
            url = req.url,
            method = req.method,
            body = req.env.spore.payload,
            on_headers = function(headers)
                for header, value in pairs(req.headers) do
                    if type(header) == "string" then
                        headers:add(header, value)
                    end
                end
            end,
        }, function(res)
            result = res
            -- Turbo HTTP client uses code instead of status
            -- change to status so that Spore can understand
            result.status = res.code
            coroutine.resume(args.thread)
        end)
        return coroutine.create(function() coroutine.yield(result) end)
    end
end

function CWNGSyncClient:authorize(username, password)
    self.client:reset_middlewares()
    self.client:enable("Format.JSON")
    self.client:enable("GinClient")
    self.client:enable("CWNGSyncAuth", {
        username = username,
        password = password,
    })
    socketutil:set_timeout(AUTH_TIMEOUTS[1], AUTH_TIMEOUTS[2])
    local ok, res = pcall(function()
        return self.client:authorize()
    end)
    socketutil:reset_timeout()
    if ok then
        return res.status == 200, res.body
    else
        -- Same reasoning as `finish`, and it matters most here: this is the one
        -- call that is handed a password.
        logger.warn("CWNGSyncClient:authorize failure:", describeFailure(res))
        return false, nil, describeFailure(res)
    end
end

local function performRequest(self, operation, timeouts, callback, label, inline)
    socketutil:set_timeout(timeouts[1], timeouts[2])
    if inline then
        -- Suspend and Wi-Fi teardown need the reply before the event returns.
        local ok, res = pcall(operation)
        socketutil:reset_timeout()
        return finish(callback, ok, res, label, true)
    end
    local co = coroutine.create(function()
        local ok, res = pcall(operation)
        finish(callback, ok, res, label)
    end)
    self.client:enable("AsyncHTTP", { thread = co })
    coroutine.resume(co)
    if UIManager.looper then UIManager:setInputTimeout() end
    socketutil:reset_timeout()
end

local function progressTimeouts(timeouts, inline)
    if inline then return PROGRESS_TIMEOUTS end
    if type(timeouts) == "table" then return timeouts end
    return PROGRESS_TIMEOUTS
end

function CWNGSyncClient:update_progress(
        username,
        password,
        document,
        progress,
        percentage,
        device,
        device_id,
        callback,
        timestamp,
        inline,
        content_digest,
        timeouts)
    self.client:reset_middlewares()
    self.client:enable("Format.JSON")
    self.client:enable("GinClient")
    self.client:enable("CWNGSyncAuth", {
        username = username,
        password = password,
    })
    self.client:enable("CWNGDeviceHeaders", { device = device, device_id = device_id })
    performRequest(self, function()
        return self.client:update_progress({
            document = document,
            content_digest = content_digest,
            progress = tostring(progress),
            percentage = percentage,
            device = device,
            device_id = device_id,
            timestamp = timestamp or os.time(),
        })
    end, progressTimeouts(timeouts, inline), callback, "CWNGSyncClient:update_progress", inline)
end

function CWNGSyncClient:get_progress(
        username,
        password,
        document,
        device,
        device_id,
        callback,
        inline,
        content_digest,
        timeouts)
    self.client:reset_middlewares()
    self.client:enable("Format.JSON")
    self.client:enable("GinClient")
    self.client:enable("CWNGSyncAuth", {
        username = username,
        password = password,
    })
    self.client:enable("CWNGDeviceHeaders", { device = device, device_id = device_id })
    performRequest(self, function()
        return self.client:get_progress({
            document = document,
            content_digest = content_digest,
            -- Tell the server this build can act on a percentage with no
            -- locator (#1366). Servers that predate it ignore the
            -- parameter; servers that understand it withhold those rows
            -- from clients that stay silent, so sending it is what opts
            -- this device into web-reader and Kobo positions.
            position_kinds = "locator,percentage",
        })
    end, progressTimeouts(timeouts, inline), callback, "CWNGSyncClient:get_progress", inline)
end

function CWNGSyncClient:report_inventory(
        username, password, device, device_id, inventory, free_space, total_space, callback)
    self.client:reset_middlewares()
    self.client:enable("Format.JSON")
    self.client:enable("GinClient")
    self.client:enable("CWNGSyncAuth", {
        username = username,
        password = password,
    })
    socketutil:set_timeout(INVENTORY_TIMEOUTS[1], INVENTORY_TIMEOUTS[2])
    local co = coroutine.create(function()
        local ok, res = pcall(function()
            return self.client:report_inventory({
                device = device,
                device_id = device_id,
                inventory = inventory,
                free_space = free_space,
                total_space = total_space,
            })
        end)
        finish(callback, ok, res, "CWNGSyncClient:report_inventory")
    end)
    self.client:enable("AsyncHTTP", {thread = co})
    coroutine.resume(co)
    if UIManager.looper then UIManager:setInputTimeout() end
    socketutil:reset_timeout()
end

function CWNGSyncClient:claim_delivery(
        username, password, device, device_id, free_space, total_space, callback, skipped)
    self.client:reset_middlewares()
    self.client:enable("Format.JSON")
    self.client:enable("GinClient")
    self.client:enable("CWNGSyncAuth", {
        username = username,
        password = password,
    })
    socketutil:set_timeout(INVENTORY_TIMEOUTS[1], INVENTORY_TIMEOUTS[2])
    local co = coroutine.create(function()
        local ok, res = pcall(function()
            return self.client:claim_delivery({
                device = device,
                device_id = device_id,
                free_space = free_space,
                total_space = total_space,
                -- Left out when empty: servers before v4.1.84 refuse the field.
                skip = skipped and #skipped > 0 and skipped or nil,
            })
        end)
        finish(callback, ok, res, "CWNGSyncClient:claim_delivery")
    end)
    self.client:enable("AsyncHTTP", {thread = co})
    coroutine.resume(co)
    if UIManager.looper then UIManager:setInputTimeout() end
    socketutil:reset_timeout()
end

local function jsonRequest(self, operation, username, password, callback, label, device, device_id, inline, limits)
    self.client:reset_middlewares()
    self.client:enable("Format.JSON")
    self.client:enable("GinClient")
    self.client:enable("CWNGSyncAuth", { username = username, password = password })
    if device_id then
        self.client:enable("CWNGDeviceHeaders", { device = device, device_id = device_id })
    end
    local timeouts = limits or (inline and PROGRESS_TIMEOUTS or INVENTORY_TIMEOUTS)
    performRequest(self, operation, timeouts, callback, label, inline)
end

function CWNGSyncClient:get_book_description(username, password, device, device_id, book_id, callback)
    local function request(done, inline)
        jsonRequest(self, function()
            return self.client:get_book_description({
                book_id = tostring(book_id),
            })
        end, username, password, done, "CWNGSyncClient:get_book_description",
            device, device_id, inline, { 1, 3 })
    end
    if UIManager.looper then
        return request(callback, false)
    end
    -- Without Turbo, AsyncHTTP falls back to blocking LuaSocket. Keep even
    -- DNS resolution off the UI thread and return only the description.
    local Trapper = require("ui/trapper")
    Trapper:wrap(function()
        local completed, text = Trapper:dismissableRunInSubprocess(function()
            local description
            request(function(ok, body)
                if ok and type(body) == "table" then description = body.description end
            end, true)
            if type(description) == "string" then return description end
        end, false, true)
        callback(completed, { description = text })
    end)
end

function CWNGSyncClient:refuse_delivery(
        username, password, device, device_id, delivery_id, claim_token, reason,
        free_space, total_space, callback)
    jsonRequest(self, function()
        return self.client:refuse_delivery({
            device = device,
            device_id = device_id,
            delivery_id = delivery_id,
            claim_token = claim_token,
            reason = reason,
            free_space = free_space,
            total_space = total_space,
        })
    end, username, password, callback, "CWNGSyncClient:refuse_delivery")
end

function CWNGSyncClient:claim_deletion(username, password, device, device_id, callback)
    jsonRequest(self, function()
        return self.client:claim_deletion({
            device = device,
            device_id = device_id,
        })
    end, username, password, callback, "CWNGSyncClient:claim_deletion")
end

function CWNGSyncClient:complete_deletion(
        username, password, device, device_id, deletion_id, claim_token,
        deleted, failure_reason, callback)
    jsonRequest(self, function()
        return self.client:complete_deletion({
            device = device,
            device_id = device_id,
            deletion_id = deletion_id,
            claim_token = claim_token,
            deleted = deleted,
            failure_reason = failure_reason,
        })
    end, username, password, callback, "CWNGSyncClient:complete_deletion")
end

function CWNGSyncClient:get_collections(username, password, device, device_id, callback)
    jsonRequest(self, function()
        return self.client:get_collections({
            device = device,
            device_id = device_id,
        })
    end, username, password, callback, "CWNGSyncClient:get_collections")
end

function CWNGSyncClient:complete_collections(
        username, password, device, device_id, revision, callback)
    jsonRequest(self, function()
        return self.client:complete_collections({
            device = device,
            device_id = device_id,
            revision = revision,
        })
    end, username, password, callback, "CWNGSyncClient:complete_collections")
end

function CWNGSyncClient:complete_delivery(
        username, password, device, device_id, delivery_id, claim_token,
        lpath, checksum, size, mtime, callback)
    self.client:reset_middlewares()
    self.client:enable("Format.JSON")
    self.client:enable("GinClient")
    self.client:enable("CWNGSyncAuth", {
        username = username,
        password = password,
    })
    socketutil:set_timeout(INVENTORY_TIMEOUTS[1], INVENTORY_TIMEOUTS[2])
    local co = coroutine.create(function()
        local ok, res = pcall(function()
            return self.client:complete_delivery({
                device = device,
                device_id = device_id,
                delivery_id = delivery_id,
                claim_token = claim_token,
                lpath = lpath,
                checksum = checksum,
                size = size,
                mtime = mtime,
            })
        end)
        finish(callback, ok, res, "CWNGSyncClient:complete_delivery")
    end)
    self.client:enable("AsyncHTTP", {thread = co})
    coroutine.resume(co)
    if UIManager.looper then UIManager:setInputTimeout() end
    socketutil:reset_timeout()
end

local function responseHeader(headers, wanted)
    if type(headers) ~= "table" then return nil end
    wanted = wanted:lower()
    for name, value in pairs(headers) do
        if type(name) == "string" and name:lower() == wanted then
            return value
        end
    end
end

-- Book bytes intentionally use LuaSocket's file sink instead of Spore's JSON
-- middleware: the latter buffers the complete body in memory. Claim and
-- completion still travel through Spore and its double-declared wire contract.
function CWNGSyncClient:download_delivery(
        username, password, device, device_id, delivery, local_path)
    -- Load the byte-stream stack only on the delivery path. KOReader ships
    -- these modules; the plugin's pure host-Lua contract tests deliberately
    -- stub only the JSON/Spore path and must remain runnable without LuaSocket.
    local http = require("socket.http")
    local ltn12 = require("ltn12")
    local mime = require("mime")
    local socket = require("socket")
    if type(delivery) ~= "table" or type(delivery.download_path) ~= "string"
            or type(delivery.claim_token) ~= "string" then
        return false, nil, nil, "invalid delivery response"
    end
    local handle, open_error = io.open(local_path, "wb")
    if not handle then
        return false, nil, nil, open_error or "could not open temporary file"
    end

    socketutil:set_timeout(socketutil.FILE_BLOCK_TIMEOUT, socketutil.FILE_TOTAL_TIMEOUT)
    local credentials = mime.b64(username .. ":" .. password):gsub("%s", "")
    local ok, code, headers, status = pcall(function()
        return socket.skip(1, http.request {
            url = self.service_url .. delivery.download_path,
            method = "GET",
            headers = {
                ["Accept-Encoding"] = "identity",
                ["Authorization"] = "Basic " .. credentials,
                ["X-CWNG-Device-ID"] = device_id,
                ["X-CWNG-Device-Name"] = device,
                ["X-CWNG-Claim-Token"] = delivery.claim_token,
            },
            sink = ltn12.sink.file(handle),
        })
    end)
    -- LuaSocket normally closes this through the sink's end-of-stream call.
    -- A transport exception can bypass that callback, so close defensively.
    pcall(handle.close, handle)
    socketutil:reset_timeout()

    if not ok then
        os.remove(local_path)
        return false, nil, nil, describeFailure(code)
    end
    if code ~= 200 then
        os.remove(local_path)
        return false, nil, nil, status or ("HTTP " .. tostring(code))
    end
    return true,
        tonumber(responseHeader(headers, "content-length")),
        responseHeader(headers, "x-cwng-checksum"),
        nil
end

-- The library manifest: which books this device should show, one page at a
-- time. `if_revision` lets an unchanged library answer in one small response.
-- timeouts: socketutil's { block, total } for this page (the longest wait for
-- the server, and for the whole answer once it starts arriving). An automatic
-- sync passes short ones (#2329); without them the page gets INVENTORY_TIMEOUTS.
function CWNGSyncClient:get_library(
        username, password, device, device_id, cursor, if_revision, limit, timeouts, callback)
    timeouts = timeouts or INVENTORY_TIMEOUTS
    self.client:reset_middlewares()
    self.client:enable("Format.JSON")
    self.client:enable("GinClient")
    self.client:enable("CWNGSyncAuth", { username = username, password = password })
    self.client:enable("CWNGDeviceHeaders", { device = device, device_id = device_id })
    socketutil:set_timeout(timeouts[1], timeouts[2])
    local co = coroutine.create(function()
        local ok, res = pcall(function()
            return self.client:get_library({
                device = device,
                device_id = device_id,
                cursor = cursor,
                limit = limit,
                if_revision = if_revision,
            })
        end)
        finish(callback, ok, res, "CWNGSyncClient:get_library")
    end)
    self.client:enable("AsyncHTTP", { thread = co })
    coroutine.resume(co)
    if UIManager.looper then UIManager:setInputTimeout() end
    socketutil:reset_timeout()
end

function CWNGSyncClient:update_read_status(
        username, password, device, device_id, book_id, document, status, callback, inline)
    jsonRequest(self, function()
        return self.client:update_read_status({
            device = device,
            device_id = device_id,
            book_id = book_id,
            document = document,
            status = status,
        })
    end, username, password, callback, "CWNGSyncClient:update_read_status", device, device_id, inline)
end

-- Pairing runs before the device has any credentials, so these two calls go
-- out without the auth middleware.
local function publicJsonRequest(self, operation, callback, label)
    self.client:reset_middlewares()
    self.client:enable("Format.JSON")
    self.client:enable("GinClient")
    socketutil:set_timeout(AUTH_TIMEOUTS[1], AUTH_TIMEOUTS[2])
    local co = coroutine.create(function()
        local ok, res = pcall(operation)
        finish(callback, ok, res, label)
    end)
    self.client:enable("AsyncHTTP", { thread = co })
    coroutine.resume(co)
    if UIManager.looper then UIManager:setInputTimeout() end
    socketutil:reset_timeout()
end

function CWNGSyncClient:pair_start(device, device_id, callback)
    publicJsonRequest(self, function()
        return self.client:pair_start({ device = device, device_id = device_id })
    end, callback, "CWNGSyncClient:pair_start")
end

function CWNGSyncClient:pair_poll(device_code, callback)
    publicJsonRequest(self, function()
        return self.client:pair_poll({ device_code = device_code })
    end, callback, "CWNGSyncClient:pair_poll")
end

-- Stream one library file (a placeholder or the real book) to `local_path`.
-- Synchronous on purpose: callers either run it between UI ticks one file at a
-- time, or while the reader is waiting for the book it just tapped. Returns
-- ok, content_length, checksum, reason, and the HTTP status when the server
-- answered with an error.
function CWNGSyncClient:download_file(
        username, password, device, device_id, url_path, local_path, timeouts)
    local http = require("socket.http")
    local ltn12 = require("ltn12")
    local mime = require("mime")
    local socket = require("socket")
    if type(url_path) ~= "string" or url_path:sub(1, 1) ~= "/" then
        return false, nil, nil, "invalid download path"
    end
    local handle, open_error = io.open(local_path, "wb")
    if not handle then
        return false, nil, nil, open_error or "could not open temporary file"
    end
    timeouts = timeouts or { socketutil.FILE_BLOCK_TIMEOUT, socketutil.FILE_TOTAL_TIMEOUT }
    socketutil:set_timeout(timeouts[1], timeouts[2])
    local credentials = mime.b64(username .. ":" .. password):gsub("%s", "")
    local ok, code, headers, status = pcall(function()
        return socket.skip(1, http.request {
            url = self.service_url .. url_path,
            method = "GET",
            headers = {
                ["Accept-Encoding"] = "identity",
                ["Authorization"] = "Basic " .. credentials,
                ["X-CWNG-Device-ID"] = device_id,
                ["X-CWNG-Device-Name"] = device,
            },
            sink = ltn12.sink.file(handle),
        })
    end)
    pcall(handle.close, handle)
    socketutil:reset_timeout()
    if not ok then
        os.remove(local_path)
        return false, nil, nil, describeFailure(code)
    end
    if code ~= 200 then
        os.remove(local_path)
        return false, nil, nil, status or ("HTTP " .. tostring(code)), tonumber(code)
    end
    return true,
        tonumber(responseHeader(headers, "content-length")),
        responseHeader(headers, "x-cwng-checksum"),
        nil
end

-- Sleep screens use a conditional, same-server transport. Redirects are
-- forbidden so an asset response can never forward Basic credentials elsewhere.
function CWNGSyncClient:_sleep_screen_request(username, password, device, device_id, method, path, body, etag, target)
    if type(path) ~= "string" or not path:match("^/syncs/sleep%-screen")
        or path:find("[\r\n]") then return false, nil, "invalid_manifest" end
    local http, ltn12, mime = require("socket.http"), require("ltn12"), require("mime")
    local json = require("json")
    local headers = {
        ["Authorization"] = "Basic " .. mime.b64(username .. ":" .. password):gsub("%s", ""),
        ["X-CWNG-Device-ID"] = device_id, ["X-CWNG-Device-Name"] = device,
        ["Accept-Encoding"] = "identity",
    }
    if etag then headers["If-None-Match"] = etag end
    local payload = body and json.encode(body)
    if payload and path == "/syncs/sleep-screen/device" then
        -- KOReader versions use different JSON libraries/null sentinels.
        -- These two trusted protocol members are the only nullable fields;
        -- encode absent values explicitly without a library-specific sentinel.
        if body.screen_width == nil then payload = payload:gsub("}%s*$", ',"screen_width":null}') end
        if body.screen_height == nil then payload = payload:gsub("}%s*$", ',"screen_height":null}') end
    end
    if payload then headers["Content-Type"] = "application/json"; headers["Content-Length"] = tostring(#payload) end
    local chunks, size, handle, sink_error = {}, 0, nil, nil
    -- Do not open/truncate a file before knowing the response: a 304 has no
    -- bytes. The bounded sink opens lazily, and closes before returning success.
    local function sink(chunk, err)
        if err then sink_error = "download_failed"; return nil, sink_error end
        if not chunk then return 1 end
        size = size + #chunk
        if size > (target and 8 * 1024 * 1024 or 128 * 1024) then sink_error = "download_failed"; return nil, sink_error end
        if target then
            if not handle then handle = io.open(target, "wb") end
            if not handle or not handle:write(chunk) then sink_error = "storage_failed"; return nil, sink_error end
        else chunks[#chunks + 1] = chunk end
        return 1
    end
    socketutil:set_timeout(10, 30)
    local called, sent, code, response = pcall(http.request, {
        url = self.service_url .. path, method = method, headers = headers,
        source = payload and ltn12.source.string(payload), sink = sink, redirect = false,
    })
    local closed = true
    if handle then closed = handle:close() end
    socketutil:reset_timeout()
    code = tonumber(code)
    if not called or not sent or sink_error or not closed or (code ~= 200 and code ~= 304) then
        if target then os.remove(target) end
        return false, nil, sink_error or (code and ("HTTP " .. code) or "download_failed")
    end
    local observed_etag = responseHeader(response, "etag")
    if code == 304 then
        if target then os.remove(target) end
        return true, { status = 304, etag = observed_etag or etag }
    end
    if target then
        local length = tonumber(responseHeader(response, "content-length"))
        if (length and length ~= size) or responseHeader(response, "content-type") ~= "image/png" then
            os.remove(target); return false, nil, "invalid_image"
        end
        return true, { status = 200, etag = observed_etag, size = size }
    end
    local decoded, result = pcall(json.decode, table.concat(chunks))
    if not decoded or type(result) ~= "table" then return false, nil, "invalid_manifest" end
    result.etag = observed_etag
    return true, result
end

function CWNGSyncClient:report_sleep_screen_device(username, password, device, device_id, report)
    -- Probe before reporting so older servers never receive this route.
    local ok, body, reason = self:authorize(username, password)
    if not ok then return false, nil, reason or "authentication_failed" end
    local available = type(body) == "table" and body.sleep_screen_v1 == true
    if type(body) == "table" and type(body.capabilities) == "table" then
        for _, capability in ipairs(body.capabilities) do if capability == "sleep_screen_v1" then available = true end end
    end
    if not available then return false, nil, "sleep_screen_unavailable" end
    return self:_sleep_screen_request(username, password, device, device_id, "PUT", "/syncs/sleep-screen/device", report)
end

function CWNGSyncClient:get_sleep_screen_manifest(username, password, device, device_id, etag)
    return self:_sleep_screen_request(username, password, device, device_id, "GET", "/syncs/sleep-screen", nil, etag)
end

function CWNGSyncClient:download_sleep_screen_image(username, password, device, device_id, path, target, etag)
    if type(path) ~= "string" or not path:match("^/syncs/sleep%-screen/image%?revision=[%w_-]+$") then
        return false, nil, "invalid_manifest"
    end
    return self:_sleep_screen_request(username, password, device, device_id, "GET", path, nil, etag, target)
end

function CWNGSyncClient:ack_sleep_screen(username, password, device, device_id, receipt)
    return self:_sleep_screen_request(username, password, device, device_id, "POST", "/syncs/sleep-screen/ack", receipt)
end

-- Phase 2: pull annotations for a document (server -> device).
function CWNGSyncClient:pull_annotations(username, password, document, device, device_id, callback)
    self.client:reset_middlewares()
    self.client:enable("Format.JSON")
    self.client:enable("GinClient")
    self.client:enable("CWNGSyncAuth", {
        username = username,
        password = password,
    })
    self.client:enable("CWNGDeviceHeaders", { device = device, device_id = device_id })
    socketutil:set_timeout(ANNOTATION_TIMEOUTS[1], ANNOTATION_TIMEOUTS[2])
    local co = coroutine.create(function()
        local ok, res = pcall(function()
            return self.client:pull_annotations({
                document = document,
            })
        end)
        finish(callback, ok, res, "CWNGSyncClient:pull_annotations")
    end)
    self.client:enable("AsyncHTTP", {thread = co})
    coroutine.resume(co)
    if UIManager.looper then UIManager:setInputTimeout() end
    socketutil:reset_timeout()
end

-- Phase 2: push annotations for a document (device -> server).
--
-- ``complete`` marks this as the device's whole live set for the document, which
-- is what lets the server observe deletions: KOReader keeps no tombstone when a
-- highlight is removed, so a delete reaches us only as an omission (#905). Only
-- pass it when the full set was actually read — the server reaps what's absent.
-- `deleted` is the list of annotation_ids this device used to have and the user
-- has since removed. The server never infers a deletion from an omission (#920),
-- so anything not named here is left alone.
--
-- Every key sent must be listed TWICE in api.json for push_annotations, in two
-- lists that Spore treats as unrelated:
--   * `payload` — Spore rebuilds the request body from exactly that list and
--     silently drops everything else, which is how #906's `complete` flag was
--     thrown away before it ever reached the wire.
--   * `required_params` or `optional_params` — Spore's validate() runs first and
--     raises "<key> is not expected for method push_annotations" on any name it
--     was not told to expect. #924 declared these two in `payload` alone, so
--     every delete cycle died inside the plugin and no request went out (#920).
-- Declaring one and not the other is not caught by review or by a server-side
-- HTTP test; tests/unit/test_cwngsync_plugin_wire_contract.py pins both.
-- `device` and `device_id` name the e-reader, so the website can say which one
-- a highlight came from.
function CWNGSyncClient:push_annotations(username, password, document, annotations, deleted, device, device_id, callback)
    self.client:reset_middlewares()
    self.client:enable("Format.JSON")
    self.client:enable("GinClient")
    self.client:enable("CWNGSyncAuth", {
        username = username,
        password = password,
    })
    self.client:enable("CWNGDeviceHeaders", { device = device, device_id = device_id })
    socketutil:set_timeout(ANNOTATION_TIMEOUTS[1], ANNOTATION_TIMEOUTS[2])
    local co = coroutine.create(function()
        local ok, res = pcall(function()
            return self.client:push_annotations({
                document = document,
                annotations = annotations,
                deleted = (deleted and #deleted > 0) and deleted or nil,
                delete_source = (deleted and #deleted > 0) and "koreader" or nil,
                device = device,
                device_id = device_id,
            })
        end)
        finish(callback, ok, res, "CWNGSyncClient:push_annotations")
    end)
    self.client:enable("AsyncHTTP", {thread = co})
    coroutine.resume(co)
    if UIManager.looper then UIManager:setInputTimeout() end
    socketutil:reset_timeout()
end

return CWNGSyncClient
