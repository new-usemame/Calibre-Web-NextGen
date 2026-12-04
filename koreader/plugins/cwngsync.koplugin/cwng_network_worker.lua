-- Only the transport runs in the child. Queue acknowledgements and UI
-- callbacks resume in the original KOReader process.
--
-- The child is a fork of the whole KOReader process. Its pages are shared with
-- the parent until either side writes to them, so a child costs little memory
-- only as long as it leaves the inherited Lua heap alone. A garbage collection
-- cycle writes a mark into every live object and so copies most of that heap,
-- and it can also run finalisers for objects the parent still owns. The child
-- therefore runs with the collector stopped; a download that would leave too
-- much garbage restarts it itself (see CWNGSyncClient). At most MAX_RUNNING
-- children exist at once, and one that outlives its deadline (LuaSocket's
-- timeouts do not cover a stuck DNS lookup) is killed.
local UI = require("ui/uimanager")
local ffiutil = require("ffi/util")
local buffer = require("string.buffer")
local logger = require("logger")
local Worker = {}
local unpack = table.unpack or unpack
local function pack(...) return { n = select("#", ...), ... } end

local MAX_RUNNING = 2
local DEFAULT_DEADLINE = 120
local POLL_INTERVAL = 0.1

local running = 0
local waiting = {}

function Worker.start(fn)
    return function(...)
        local co = coroutine.create(fn)
        local ok, err = coroutine.resume(co, ...)
        if not ok then logger.warn("CWNG background continuation:", err) end
    end
end

local function release()
    -- A woken waiter inherits this slot until its scheduled callback runs.
    local nextco = table.remove(waiting, 1)
    if nextco then
        UI:scheduleIn(0, function()
            local ok, err = coroutine.resume(nextco)
            if not ok then logger.warn("CWNG background continuation:", err) end
        end)
    else
        running = running - 1
    end
end

-- deadline: seconds the child may run before it is killed.
function Worker.await(task, deadline)
    local co = assert(coroutine.running(), "CWNG network request outside continuation")
    deadline = deadline or DEFAULT_DEADLINE
    UI:preventStandby()
    if running >= MAX_RUNNING then
        waiting[#waiting + 1] = co
        coroutine.yield()
    else
        running = running + 1
    end
    -- An anonymous file can hold a manifest larger than a pipe buffer.
    local reply = io.tmpfile()
    if not reply then
        release()
        UI:allowStandby()
        error("CWNG could not allocate worker reply")
    end
    local started_worker, worker_pid = pcall(ffiutil.runInSubProcess, function()
        collectgarbage("stop")
        local result = pack(pcall(task))
        if not result[1] then
            result = pack(false, "CWNG network worker failed: " .. tostring(result[2]))
        end
        assert(reply:write(buffer.encode(result)))
        assert(reply:flush())
    end)
    local pid = started_worker and tonumber(worker_pid)
    if not pid or pid <= 0 then
        reply:close()
        release()
        UI:allowStandby()
        error("CWNG could not start network worker")
    end
    local started = os.time()
    local killed = false
    local function collect()
        if not ffiutil.isSubProcessDone(pid) then
            if not killed and os.time() - started > deadline and ffiutil.terminateSubProcess then
                killed = true
                logger.warn("CWNG network worker timed out after", deadline, "seconds")
                ffiutil.terminateSubProcess(pid)
            end
            UI:scheduleIn(POLL_INTERVAL, collect)
            return
        end
        local ok, result = pcall(function()
            assert(reply:seek("set", 0))
            return buffer.decode(assert(reply:read("*a")))
        end)
        reply:close()
        release()
        UI:allowStandby()
        if killed then
            result = pack(false, "timeout: the request took too long")
        elseif not ok then
            result = pack(false, "CWNG network worker returned no reply")
        end
        local resumed, err = coroutine.resume(co, unpack(result, 1, result.n))
        if not resumed then logger.warn("CWNG background continuation:", err) end
    end
    UI:scheduleIn(POLL_INTERVAL, collect)
    local result = pack(coroutine.yield())
    if not result[1] then error(result[2]) end
    return unpack(result, 2, result.n)
end

return Worker
