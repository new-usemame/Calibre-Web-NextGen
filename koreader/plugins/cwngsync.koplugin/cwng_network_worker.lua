-- Only the transport runs in the child. Queue acknowledgements and UI
-- callbacks resume in the original KOReader process.
local UI = require("ui/uimanager")
local ffiutil = require("ffi/util")
local buffer = require("string.buffer")
local logger = require("logger")
local Worker = {}
local unpack = table.unpack or unpack
local function pack(...) return { n = select("#", ...), ... } end

function Worker.start(fn)
    return function(...)
        local co = coroutine.create(fn)
        local ok, err = coroutine.resume(co, ...)
        if not ok then logger.warn("CWNG background continuation:", err) end
    end
end

function Worker.await(task)
    local co = assert(coroutine.running(), "CWNG network request outside continuation")
    -- An anonymous file can hold a manifest larger than a pipe buffer.
    local reply = io.tmpfile()
    if not reply then error("CWNG could not allocate worker reply") end
    local pid = ffiutil.runInSubProcess(function()
        local result = pack(pcall(task))
        if not result[1] then result = pack(false, "CWNG network worker failed") end
        assert(reply:write(buffer.encode(result)))
        assert(reply:flush())
    end)
    if not pid then reply:close(); error("CWNG could not start network worker") end
    UI:preventStandby()
    local function collect()
        if not ffiutil.isSubProcessDone(pid) then
            UI:scheduleIn(0.1, collect)
            return
        end
        local ok, result = pcall(function()
            assert(reply:seek("set", 0))
            return buffer.decode(assert(reply:read("*a")))
        end)
        reply:close()
        UI:allowStandby()
        if not ok then result = pack(false, "CWNG network worker returned no reply") end
        local resumed, err = coroutine.resume(co, unpack(result, 1, result.n))
        if not resumed then logger.warn("CWNG background continuation:", err) end
    end
    UI:scheduleIn(0.1, collect)
    local result = pack(coroutine.yield())
    if not result[1] then error(result[2]) end
    return unpack(result, 2, result.n)
end

return Worker
