-- Desktop CI uses Lua 5.4. Exercise the real worker's parent scheduler with
-- a deterministic child launcher. LuaJIT runs the native fork tests instead.
local fixture = { now = 100, holds = 0, active = 0, peak = 0, killed = 0, in_child = false }
local scheduled, children, replies = {}, {}, {}
local next_pid, next_reply = 0, 0

package.loaded["ui/uimanager"] = {
    scheduleIn = function(_, _, task) scheduled[#scheduled + 1] = task end,
    preventStandby = function() fixture.holds = fixture.holds + 1 end,
    allowStandby = function() fixture.holds = fixture.holds - 1 end,
}
package.loaded["ffi/util"] = {
    runInSubProcess = function(task)
        if fixture.launch_error then error("worker startup hook failed") end
        next_pid = next_pid + 1
        children[next_pid] = { task = task, stalled = fixture.stall_next }
        fixture.stall_next = false
        fixture.active = fixture.active + 1
        fixture.peak = math.max(fixture.active, fixture.peak)
        return next_pid
    end,
    isSubProcessDone = function(pid)
        local child = children[pid]
        if not child then return true end
        if child.stalled then return false end
        if not child.polled then
            child.polled = true
            return false
        end
        fixture.in_child = true
        local ok, err = pcall(child.task)
        fixture.in_child = false
        collectgarbage("restart")
        assert(ok, err)
        children[pid] = nil
        fixture.active = fixture.active - 1
        return true
    end,
    terminateSubProcess = function(pid)
        children[pid] = nil
        fixture.killed = fixture.killed + 1
        fixture.active = fixture.active - 1
    end,
}
package.loaded["string.buffer"] = {
    encode = function(value)
        next_reply = next_reply + 1
        local token = tostring(next_reply)
        replies[token] = value
        return token
    end,
    decode = function(token)
        local value = assert(replies[token], "missing child response")
        replies[token] = nil
        return value
    end,
}
package.loaded.logger = { warn = function() end }
os.time = function() return fixture.now end

function fixture.runUntil(ready)
    for _ = 1, 100 do
        if ready() then return end
        assert(table.remove(scheduled, 1), "worker stopped scheduling progress")()
    end
    error("worker did not finish")
end

return fixture
