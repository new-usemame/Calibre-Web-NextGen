--[[
What leaving a book owes the server: its position, its read status and its
highlights, captured while the book is still open and kept on the device until
the server has them. On suspend or Wi-Fi teardown, only the open book's
position and read status can go out. The next connection delivers the rest.

The queue is keyed by document digest, so the latest capture of a book
replaces an older one. `seq` tells a delivery that finished late whether it
delivered the entry that is still queued or one that has since been replaced.
]]

local Library = require("cwng_library")

local Pending = {}

-- Whether two captures address the same file. A digest one of them could not
-- read says nothing, so only two different digests are two files.
local function sameFile(a, b)
    return a.content_digest == nil or b.content_digest == nil or a.content_digest == b.content_digest
end

-- Record a capture. Returns the sequence number to settle it with.
function Pending.record(queue, entry)
    local previous = queue[entry.document]
    entry.seq = ((previous and previous.seq) or 0) + 1
    -- A status or highlight change that has not reached the server yet must
    -- survive a later capture that carries no change of its own, from the
    -- same account.
    if previous and previous.owner == entry.owner then
        if entry.percentage == nil then
            entry.progress = previous.progress
            entry.content_digest = previous.content_digest
            entry.percentage = previous.percentage
            entry.captured_at = previous.captured_at
            entry.queued_at = previous.queued_at
            entry.explicit = previous.explicit
        elseif entry.progress ~= nil and entry.progress == previous.progress
                and sameFile(entry, previous) then
            entry.content_digest = entry.content_digest or previous.content_digest
            -- A retry of an explicit Push can still be queued. A capture of
            -- that same position must stay that Push, with its later time,
            -- unless the clock has been set back since.
            local previous_time, now = tonumber(previous.captured_at), tonumber(entry.queued_at)
            if previous_time and previous_time >= (tonumber(entry.captured_at) or 0)
                    and not (now and previous_time > now) then
                entry.captured_at = previous_time
                entry.explicit = entry.explicit or previous.explicit
            end
        end
        if entry.status == nil then entry.status = previous.status end
        if entry.annotations == nil then entry.annotations = previous.annotations end
    end
    queue[entry.document] = entry
    return entry.seq
end

-- Remove what was captured under another account (another user or server):
-- its book ids and positions belong there. A capture from before owners were
-- recorded is taken to be the current account's. Returns how many were dropped.
function Pending.dropOtherAccounts(queue, owner)
    local dropped = 0
    for document, entry in pairs(queue) do
        if entry.owner ~= nil and entry.owner ~= owner then
            queue[document] = nil
            dropped = dropped + 1
        end
    end
    return dropped
end

-- Settle the whole entry, or only the position and status delivered inline.
-- A newer capture of the same book must survive either kind of settlement.
function Pending.settle(queue, document, delivered, reading)
    local entry = queue[document]
    if not entry then return false end
    if entry.seq ~= delivered.seq then
        -- Captured again meanwhile. The same reading, or the same Push, of the
        -- same position has gone out; whatever else it carries has not.
        local same_position = entry.progress ~= nil and entry.progress == delivered.progress
            and sameFile(entry, delivered)
            and entry.captured_at == delivered.captured_at
            and not entry.explicit == not delivered.explicit
        if not same_position or (reading and not reading.progress) then return false end
        reading = { progress = true }
    end
    if reading then
        if not reading.progress and not reading.status then return false end
        if reading.progress then entry.progress, entry.percentage = nil, nil end
        if reading.status then entry.status = nil end
        if (entry.progress ~= nil and entry.percentage ~= nil) or entry.status or entry.annotations then
            return true
        end
    end
    queue[document] = nil
    return true
end

-- Trim a capture to what the reader actually did. A book opened and closed
-- without a page turned says nothing about the position (sending "page 1"
-- would pull every other device back to the start), and "reading" is the tag
-- KOReader puts on any book it opens. Returns nil when nothing is left.
-- Whether the reader moved in the book since it opened (or since a position
-- from another device was applied): the position now against the one then.
-- Page events are no guide, KOReader sends them while a book loads and when
-- a pulled position is applied. With no starting point recorded, assume they
-- did: losing reading is worse than resending it.
function Pending.movedSince(baseline, progress)
    if baseline == nil then return true end
    return tostring(progress) ~= baseline
end

function Pending.trimUnmoved(entry, moved)
    if moved then return entry end
    entry.progress, entry.percentage = nil, nil
    if entry.status == "reading" then entry.status = nil end
    if entry.status == nil and entry.annotations == nil then return nil end
    return entry
end

-- Which highlights a book has and what each says: compared with the same taken
-- when the book opened, it tells whether the reader highlighted, noted or
-- deleted anything, turning a page or not.
function Pending.annotationsFingerprint(list)
    local parts = {}
    for _, a in ipairs(list or {}) do
        parts[#parts + 1] = table.concat({ tostring(a.annotation_id), tostring(a.highlighted_text),
            tostring(a.note_text), tostring(a.color) }, "\0")
    end
    table.sort(parts)
    return table.concat(parts, "\n")
end

-- Whether a queued position should still be sent, given what the server holds
-- now. A position another device recorded after this one was captured is
-- newer reading, and sending the old one late would overwrite it. Also
-- returns the reading time to send it with.
function Pending.shouldSendProgress(entry, remote, device_id, now)
    local read_at = entry.captured_at
    if type(remote) ~= "table" or remote.percentage == nil then return true, read_at end
    local observed = tonumber(remote.observed_timestamp)
    local read_time = tonumber(read_at)
    local winning_time = read_time and math.max(read_time, observed or read_time)
    if remote.device_id ~= nil and remote.device_id == device_id then
        -- The queue holds this device's latest reading, so a move or a Push
        -- wins over its own last report, even one dated ahead of this clock.
        if winning_time and (entry.explicit or remote.progress ~= entry.progress) then return true, winning_time end
        return true, read_at
    end
    -- A Push going out as it is pressed is the reader's decision, whatever
    -- the other device's clock said. One that waited offline has to be newer.
    if entry.explicit and now and read_time and now >= read_time and now - read_time < 120 then
        return true, winning_time
    end
    local remote_time = observed or tonumber(remote.timestamp)
    -- A server without an observation clock can only compare when it got
    -- the remote place with when this device queued its own.
    local local_time = entry.captured_at
    if observed == nil then local_time = entry.queued_at or local_time end
    local captured = tonumber(local_time)
    if remote_time and captured and remote_time > captured then return false end
    return true, read_at
end

-- The CWNG read status to send for a KOReader status, or nil when there is
-- nothing to say. "Unread" is only sent to undo a status this device sent
-- before; a book that is merely open says nothing new.
function Pending.statusToSend(koreader_status, already_sent)
    local status = Library.serverStatus(koreader_status)
    if status == nil or status == already_sent then return nil end
    if status == "unread" and already_sent == nil then return nil end
    return status
end

return Pending
