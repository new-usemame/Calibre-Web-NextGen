--[[
Automatic sync around reading, without a "sync now" button and without ever
turning Wi-Fi on behind the reader's back. Mixed into the CWNGSync plugin
class by main.lua.

  * Leaving a book (closing it, the device going to sleep, a few page turns)
    captures its position, read status and highlights while it is still open
    and queues them on the device (cwng_pending.lua decides the queue rules).
  * Whenever the device is online (a connection comes up, it wakes, the
    library is shown) the queue is delivered, then the library, the open
    book's position and any books sent from the website are brought in.
  * Marking a book finished or reading from the library screen is queued the
    same way.
]]

local Device = require("device")
local DocSettings = require("docsettings")
local Json = require("json")
local Library = require("cwng_library")
local NetworkMgr = require("ui/network/manager")
local Pending = require("cwng_pending")
local SyncLogic = require("sync_logic")
local UIManager = require("ui/uimanager")
local logger = require("logger")

local Foreign = require("cwng_foreign_annotations")
local AutoSync = {}

local function bookSettings(plugin, file)
    local reader
    local ui = plugin.ui
    if ui and ui.doc_settings and ui.document and ui.document.file == file then return ui.doc_settings end
    local ReaderUI = package.loaded["apps/reader/readerui"]
    reader = ReaderUI and ReaderUI.instance
    if reader and reader.document and reader.document.file == file then return reader.doc_settings end
    if type(file) == "string" and type(DocSettings.open) == "function" then
        local ok, settings = pcall(DocSettings.open, DocSettings, file)
        if ok then return settings end
    end
end

function AutoSync:filterForeignAnnotations(file, payload)
    return Foreign.filterPayload(payload, Foreign.proofs(bookSettings(self, file), self))
end

local PENDING_KEY = "cwngsync_pending"
local PUSHED_STATUS_KEY = "cwngsync_pushed_status"
-- Shared with main.lua's highlight sync: the ids this device last pushed.
local ANNOTATION_WATERMARK_KEY = "cwasync_pushed_annotation_ids"
-- After waking, the device takes a few seconds to rejoin Wi-Fi by itself.
local ONLINE_RETRY_DELAYS = { 3, 10, 30 }
local ONLINE_DEBOUNCE = 20
local DELIVERY_CHECK_INTERVAL = 5 * 60

-- One delivery run at a time, whichever plugin instance (library or reader)
-- started it.
local shared = { plugin = nil }

local function readerInstance()
    local ReaderUI = package.loaded["apps/reader/readerui"]
    return ReaderUI and ReaderUI.instance
end

local function decodeBody(body)
    if type(body) == "string" and body:find("^%s*{") then
        local ok, decoded = pcall(Json.decode, body)
        if ok then return decoded end
    end
    return body
end

-- A 4xx other than an auth failure will not change on retry (the server does
-- not know this book, or refused the value): give up on that part rather than
-- queue it forever. Anything else is transient.
-- A refusal that sending again will not change, so the queued change is let
-- go. Sign-in failures are not (a new password fixes them), and neither are
-- "too slow", "too early" or "too many requests": those ask to try later.
local RETRY_LATER = { [401] = true, [403] = true, [408] = true, [425] = true, [429] = true }
local function isFinalRefusal(reason)
    local code = tonumber(tostring(reason or ""):match("^HTTP (%d+)$"))
    return code ~= nil and code >= 400 and code < 500 and not RETRY_LATER[code]
end

function AutoSync:readPending()
    local queue = G_reader_settings:readSetting(PENDING_KEY)
    return type(queue) == "table" and queue or {}
end

function AutoSync:writePending(queue)
    if next(queue) == nil then
        G_reader_settings:delSetting(PENDING_KEY)
    else
        G_reader_settings:saveSetting(PENDING_KEY, queue)
    end
    pcall(G_reader_settings.flush, G_reader_settings)
end

-- Write one setting into a book's sidecar, through the reader when the book
-- is open there (its own flush would otherwise overwrite ours).
function AutoSync:saveBookSetting(file, key, value)
    if type(file) ~= "string" then return end
    if key == ANNOTATION_WATERMARK_KEY then
        value = Foreign.filterIds(value, Foreign.proofs(bookSettings(self, file), self))
    end
    local reader = readerInstance()
    if reader and reader.document and reader.document.file == file and reader.doc_settings then
        reader.doc_settings:saveSetting(key, value)
        return
    end
    local ok, err = pcall(function()
        local doc_settings = DocSettings:open(file)
        doc_settings:saveSetting(key, value)
        doc_settings:flush()
    end)
    if not ok then logger.warn("CWNGSync: could not update book settings", file, err) end
end

-- What the open book owes the server, read while it is still open.
-- explicit: the reader asked to send the position, moved or not.
function AutoSync:captureOpenBook(with_annotations, explicit)
    if not self:hasCurrentDocument() then return nil end
    local digest = self:getDocumentDigest()
    if not digest then return nil end
    local ok_progress, progress = pcall(self.getLastProgress, self)
    local ok_percent, percentage = pcall(self.getLastPercent, self)
    if not (ok_progress and ok_percent) or progress == nil then return nil, digest end
    local doc_settings = self.ui.doc_settings
    local summary = doc_settings and doc_settings:readSetting("summary") or {}
    local entry = {
        document = digest,
        file = self:getCurrentDocumentFile(),
        progress = tostring(progress),
        percentage = percentage,
        captured_at = os.time(),
        status = Pending.statusToSend(summary.status,
            doc_settings and doc_settings:readSetting(PUSHED_STATUS_KEY)),
    }
    local moved = explicit or Pending.movedSince(self.opened_progress, progress)
    if with_annotations and self.settings.sync_annotations then
        local DeviceAnnotations = require("device_annotations")
        local provider = DeviceAnnotations.getProvider(self.ui, digest)
        if provider and provider.push_all_local then
            local plan = SyncLogic.planLocalContribution(provider, nil, self:readAnnotationWatermark())
            -- Unreadable is not "no highlights": leave the last snapshot queued.
            -- A highlight made without turning a page counts: the position
            -- stays behind, the highlight does not.
            if plan.known and (moved or #plan.deletions > 0
                    or Pending.annotationsFingerprint(plan.list) ~= self.opened_annotations) then
                entry.annotations = self:filterForeignAnnotations(entry.file, { list = plan.list, deletions = plan.deletions })
            end
        end
    end
    return Pending.trimUnmoved(entry, moved), digest
end

-- The book's highlights as they are now, as the point a later capture is
-- compared with. Called when the book is ready and after the server's
-- highlights are drawn in it.
function AutoSync:recordOpenedAnnotations()
    self.opened_annotations = nil
    local digest = self:hasCurrentDocument() and self:getDocumentDigest()
    if not digest then return end
    local ok, provider = pcall(require("device_annotations").getProvider, self.ui, digest)
    if not (ok and provider and provider.push_all_local) then return end
    local list, known = SyncLogic.resolveLocalSet(provider)
    if known then self.opened_annotations = Pending.annotationsFingerprint(list) end
end

-- Where the book stands now, as the point a later capture is compared with
-- to tell whether the reader moved. Called when the book is ready and after
-- a position from another device is applied.
function AutoSync:recordOpenedPosition()
    local ok, progress = pcall(self.getLastProgress, self)
    self.opened_progress = (ok and progress ~= nil) and tostring(progress) or nil
end

-- Persist a snapshot while the book is still open.
function AutoSync:recordOpenBook(with_annotations, explicit)
    if not self:isConfigured() then return false, "not connected" end
    local entry, document = self:captureOpenBook(with_annotations, explicit)
    if not entry then
        if not self:hasCurrentDocument() then return false, "no book" end
        return false, nil, document
    end
    local queue = self:readPending()
    entry.owner = self:accountOwner()
    if self.pending_pull and self.pending_pull.document == entry.document then
        entry.awaiting_pull = true
        entry.pull_baseline = self.pending_pull.baseline
    end
    Pending.record(queue, entry)
    self:writePending(queue)
    return true, nil, entry.document
end

-- Capture and deliver during normal use or on an explicit push.
function AutoSync:queueOpenBook(with_annotations, on_done, explicit, retry_held)
    local captured, reason = self:recordOpenBook(with_annotations, explicit)
    if reason then
        if on_done then on_done(false, reason) end
    elseif NetworkMgr:isConnected() then
        self:flushPending(on_done, retry_held or (self.pending_pull and self.pending_pull.failed))
    elseif on_done then
        if captured then on_done(false, "offline") else on_done(true) end
    end
end

-- The library screen's "Mark as finished / reading / on hold".
function AutoSync:noteStatusChange(doc_settings, summary)
    if not self:isConfigured() or not self.settings.auto_sync then return end
    if type(doc_settings) ~= "table" or type(summary) ~= "table" then return end
    local file = doc_settings:readSetting("doc_path")
    if type(file) ~= "string" then return end
    local reader = readerInstance()
    if reader and reader.document and reader.document.file == file then
        return -- leaving the book will carry it
    end
    local status = Pending.statusToSend(summary.status, doc_settings:readSetting(PUSHED_STATUS_KEY))
    if not status then return end
    local entry = { file = file, status = status, captured_at = os.time() }
    local book_id = Library.placeholderAt(self:getLibraryState(), file)
    if book_id and self:isLibraryPlaceholder(file) then
        -- A cloud book has no bytes to digest; the server knows it by id.
        entry.document = "book:" .. book_id
        entry.book_id = book_id
    else
        entry.document = self:getDocumentDigest(file)
        if not entry.document then return end
    end
    local queue = self:readPending()
    entry.owner = self:accountOwner()
    Pending.record(queue, entry)
    self:writePending(queue)
    if NetworkMgr:isConnected() then self:flushPending() end
end

function AutoSync:installStatusHook()
    shared.plugin = self
    local ok, filemanagerutil = pcall(require, "apps/filemanager/filemanagerutil")
    if not ok or filemanagerutil._cwngsync_original_saveSummary then return end
    local original = filemanagerutil.saveSummary
    filemanagerutil._cwngsync_original_saveSummary = original
    filemanagerutil.saveSummary = function(doc_settings_or_file, summary, ...)
        local result = original(doc_settings_or_file, summary, ...)
        local plugin = shared.plugin
        if plugin then
            local noted, err = pcall(plugin.noteStatusChange, plugin, result, summary)
            if not noted then logger.warn("CWNGSync: status hook failed", err) end
        end
        return result
    end
end

function AutoSync:bookIdFor(file)
    for id, known in pairs(self:getLibraryState().books or {}) do
        if known.path == file then return tonumber(id) end
    end
    return nil
end

-- Deliver one queued entry: position (unless another device has read on
-- since), then read status, then highlights. The inline path only sends the
-- reading fields that can be settled before the event returns.
function AutoSync:deliverPending(client, entry, done, isCurrent, inline)
    local s = {username = self.settings.username, password = self.settings.password}
    local steps = {}
    local settled = {}
    local function finish(ok, reason) done(ok, reason, settled) end

    if entry.percentage ~= nil and entry.progress ~= nil then
        steps[#steps + 1] = function(continue)
            client:get_progress(s.username, s.password, entry.document, Device.model, self.device_id, function(ok, body, reason)
                if isCurrent and not isCurrent() then return end
                if not ok and reason ~= "HTTP 404" then return finish(false, reason) end
                local remote = ok and decodeBody(body) or nil
                if not Pending.shouldSendProgress(entry, remote, self.device_id) then
                    logger.info("CWNGSync: newer position from another device; not sending the queued one")
                    settled.progress = true
                    return continue()
                end
                client:update_progress(s.username, s.password, entry.document, entry.progress,
                    entry.percentage, Device.model, self.device_id, function(sent, _body, send_reason)
                        if isCurrent and not isCurrent() then return end
                        if sent or isFinalRefusal(send_reason) then
                            settled.progress = true
                            return continue()
                        end
                        finish(false, send_reason)
                    end, entry.captured_at, inline)
            end, inline)
        end
    end

    if entry.status then
        steps[#steps + 1] = function(continue)
            local book_id = entry.book_id or self:bookIdFor(entry.file)
            local document = entry.document
            if type(document) == "string" and document:match("^book:") then document = nil end
            client:update_read_status(s.username, s.password, Device.model, self.device_id,
                book_id, document, entry.status, function(sent, _body, reason)
                    if isCurrent and not isCurrent() then return end
                    if sent then
                        self:saveBookSetting(entry.file, PUSHED_STATUS_KEY, entry.status)
                    end
                    if sent or isFinalRefusal(reason) then
                        settled.status = true
                        return continue()
                    end
                    finish(false, reason)
                end, inline)
        end
    end

    if not inline and entry.annotations and type(entry.annotations.list) == "table" then
        steps[#steps + 1] = function(continue)
            local payload = self:filterForeignAnnotations(entry.file, entry.annotations)
            local list, deletions = payload.list, payload.deletions
            if #list == 0 and #deletions == 0 then
                self:saveBookSetting(entry.file, ANNOTATION_WATERMARK_KEY, {})
                return continue()
            end
            client:push_annotations(s.username, s.password, entry.document, list, deletions,
                Device.model, self.device_id,
                function(sent, _body, reason)
                    if isCurrent and not isCurrent() then return end
                    if sent then
                        self:saveBookSetting(entry.file, ANNOTATION_WATERMARK_KEY,
                            SyncLogic.annotationIds(list))
                        return continue()
                    end
                    if isFinalRefusal(reason) then return continue() end
                    finish(false, reason)
                end)
        end
    end

    local index = 0
    local function continue()
        index = index + 1
        local step = steps[index]
        if not step then return finish(true) end
        step(continue)
    end
    continue()
end

-- Make a bounded last-chance push while Wi-Fi is still available.
function AutoSync:sendOpenBookBeforeOffline()
    local _, _, document = self:recordOpenBook(true)
    if not document or not NetworkMgr:isConnected() then return end
    local entry = self:readPending()[document]
    if not entry or entry.awaiting_pull or (entry.owner ~= nil and entry.owner ~= self:accountOwner()) then return end
    if not entry.status and (entry.progress == nil or entry.percentage == nil) then return end

    local seq = entry.seq
    local delivered, err = pcall(function()
        self:deliverPending(self:newSyncClient(), entry, function(ok, reason, settled)
            local current = self:readPending()
            if Pending.settle(current, document, seq, settled) then self:writePending(current) end
            if not ok then logger.info("CWNGSync: queued sync kept for later:", reason) end
        end, nil, true)
    end)
    if not delivered then logger.warn("CWNGSync: queued sync failed", err) end
end

-- Recheck a capture even if its book has since been closed. A real
-- difference needs a reader decision; network errors leave the capture durable.
function AutoSync:compareHeld(client, entry, done)
    local owner = self:accountOwner()
    client:get_progress(self.settings.username, self.settings.password, entry.document,
        Device.model, self.device_id, function(ok, body, reason)
            if self:accountOwner() ~= owner then return done(nil, "account changed") end
            if not ok then
                if reason == "HTTP 404" then return done(true) end
                return done(nil, reason or "position comparison failed")
            end
            local remote = decodeBody(body)
            if type(remote) ~= "table" then return done(nil, "invalid position response") end
            if entry.percentage == nil then return done(true) end
            if remote.percentage == nil then
                if next(remote) == nil or remote.book_known == false then return done(true) end
                -- Some clients receive metadata even when there is no position.
                if remote.position_kinds_available then return done(nil, "server position unavailable") end
                if not remote.progress then return done(true) end
                return done(nil, "invalid position response")
            end
            if remote.progress ~= nil and (remote.progress == entry.pull_baseline or remote.progress == entry.progress) then
                return done(true)
            end
            local percentage = tonumber(remote.percentage)
            if not percentage then return done(nil, "invalid position response") end
            local ConfirmBox = require("ui/widget/confirmbox")
            local name = (entry.file or entry.document):match("[^/]+$")
            done(nil, "position awaiting choice")
            UIManager:show(ConfirmBox:new{
                dismissable = false,
                text = string.format("Reading position for %s: Kindle %.1f%%, server %.1f%%.", name,
                    entry.percentage * 100, percentage * 100),
                ok_text = "Use Kindle position", cancel_text = "Keep server position",
                ok_callback = function() done(true, nil, os.time()) end,
                cancel_callback = function() done(false) end,
            })
        end)
end

-- A manual pull can arrive while a different plugin instance is uploading.
function AutoSync:afterActiveFlush(callback)
    if not shared.flushing then return false end
    table.insert(shared.flushing, callback)
    return true
end

-- Deliver everything queued, one request at a time. on_done(ok, reason).
function AutoSync:flushPending(on_done, retry_held)
    if shared.flushing then
        if retry_held then shared.flushing.retry_held = true end
        if on_done then table.insert(shared.flushing, on_done) end
        return
    end
    local waiters = { retry_held = retry_held }
    if on_done then table.insert(waiters, on_done) end
    shared.flushing = waiters
    local function finish(ok, reason)
        if shared.flushing ~= waiters then return end
        shared.flushing = nil
        for _, callback in ipairs(waiters) do
            local called, err = pcall(callback, ok, reason)
            if not called then logger.warn("CWNGSync: flush callback failed", err) end
        end
    end
    if not self:isConfigured() then return finish(false, "not connected") end
    local owner = self:accountOwner()
    local function isCurrent()
        return shared.flushing == waiters and self:accountOwner() == owner
    end
    local client
    local function nextEntry()
        if shared.flushing ~= waiters then return end
        if self:accountOwner() ~= owner then return finish(false, "account changed") end
        local queue = self:readPending()
        if Pending.dropOtherAccounts(queue, owner) > 0 then self:writePending(queue) end
        local held
        for document, entry in pairs(queue) do
            if entry.awaiting_pull then
                held = entry
            else
                if not NetworkMgr:isConnected() then return finish(false, "offline") end
                if not client then
                    local ok, value = pcall(self.newSyncClient, self)
                    if not ok then return finish(false, tostring(value)) end
                    client = value
                end
                local seq = entry.seq
                local called, err = pcall(self.deliverPending, self, client, entry, function(ok, reason)
                    if not isCurrent() then return finish(false, "account changed") end
                    if not ok then return finish(false, reason) end
                    local current = self:readPending()
                    if self:accountOwner() == owner and Pending.settle(current, document, seq) then
                        self:writePending(current)
                    end
                    UIManager:nextTick(nextEntry)
                end, isCurrent)
                if not called then finish(false, tostring(err)) end
                return
            end
        end
        if held then
            if not waiters.retry_held then return finish(false, "position awaiting comparison") end
            if not NetworkMgr:isConnected() then return finish(false, "offline") end
            local waiting_for_choice = false
            local function compared(use_local, reason, chosen_at)
                -- Release the network queue while a reader considers a conflict.
                if not waiting_for_choice and not isCurrent() then return end
                if reason == "position awaiting choice" then waiting_for_choice = true end
                if use_local == nil then return finish(false, reason) end
                if self:accountOwner() ~= owner then
                    if not waiting_for_choice then finish(false, "account changed") end
                    return
                end
                local current = self:readPending()
                local entry = current[held.document]
                if entry and entry.seq == held.seq and entry.awaiting_pull then
                    entry.awaiting_pull, entry.pull_baseline = nil, nil
                    if chosen_at then entry.captured_at = chosen_at end
                    if not use_local then
                        entry.progress, entry.percentage = nil, nil
                        if not entry.status and not entry.annotations then current[held.document] = nil end
                    end
                    self:writePending(current)
                    if self.pending_pull and self.pending_pull.document == held.document then
                        self.pending_pull = nil
                    end
                end
                if waiting_for_choice then
                    self:flushPending(function()
                        if not use_local and self:accountOwner() == owner and self.hasCurrentDocument
                                and self:hasCurrentDocument() and self:getDocumentDigest() == held.document then
                            self:getProgress(false, true)
                        end
                    end, true)
                else
                    UIManager:nextTick(nextEntry)
                end
            end
            local started, err = pcall(function()
                client = client or self:newSyncClient()
                self:compareHeld(client, held, compared)
            end)
            if not started and not waiting_for_choice then finish(false, tostring(err)) end
            return
        end
        finish(true)
    end
    waiters.next_entry = nextEntry
    nextEntry()
end

function AutoSync:pauseAutomaticSync()
    -- The next connection can deliver immediately, including after a brief drop.
    -- Callbacks from an interrupted flush must leave the queue for that run.
    shared.last_online = nil
    if shared.flushing and shared.flushing.next_entry then
        UIManager:unschedule(shared.flushing.next_entry)
    end
    shared.flushing = nil
    for _, key in ipairs({ "online_retry_task", "online_event_task" }) do
        if self[key] then
            UIManager:unschedule(self[key])
            self[key] = nil
        end
    end
    if self.periodic_push_scheduled then
        UIManager:unschedule(self.periodic_push_task)
        self.periodic_push_scheduled = false
        self.page_update_counter = 0
    end
    self:cancelSleepScreenSync()
end

-- Checking the delivery queue scans the device and uploads its inventory.
-- A tiny timestamp on disk shares the cooldown across book opens and restarts.
function AutoSync:checkDeliveriesIfDue()
    -- Wi-Fi may have disconnected while the pending reading updates flushed.
    if not NetworkMgr:isConnected() then return end
    local owner = require("ffi/sha2").md5(self:accountOwner())
    local path = require("datastorage"):getSettingsDir() .. "/cwngsync_delivery_" .. owner
    local now = os.time()
    local stamp = io.open(path, "rb")
    if stamp then
        local bytes = stamp:read(20)
        stamp:close()
        local last = tonumber(bytes)
        if last and now >= last and now - last < DELIVERY_CHECK_INTERVAL then return end
    end
    -- A read-only/full settings directory must still allow a delivery check.
    stamp = io.open(path, "wb")
    if stamp then
        stamp:write(tostring(now))
        stamp:close()
    end
    self:collectDeliveries(false, false)
end

-- The device is online: deliver what is owed, then bring things in.
function AutoSync:onDeviceOnline(force)
    if not self:isConfigured() or not NetworkMgr:isConnected() then return end
    local now = os.time()
    if not force and shared.last_online and now - shared.last_online < ONLINE_DEBOUNCE then return end
    shared.last_online = now
    local auto = self.settings.auto_sync
    local library = self:libraryEnabled()
    if not auto and not library then return end
    self:syncSleepScreen(true)
    self:flushPending(function(ok)
        if ok and auto and self:hasCurrentDocument() then
            self:getProgress(false, false)
        end
        if library then self:syncLibrary({}) end
        self:syncDeviceCapabilities(false, false)
        self:checkDeliveriesIfDue()
    end, true)
end

-- After waking, look for the connection the device restores by itself; never
-- turn Wi-Fi on from here.
function AutoSync:onlineSoon(attempt)
    attempt = attempt or 1
    if self.online_retry_task then UIManager:unschedule(self.online_retry_task) end
    self.online_retry_task = function()
        self.online_retry_task = nil
        if NetworkMgr:isConnected() then
            self:onDeviceOnline()
        elseif attempt < #ONLINE_RETRY_DELAYS then
            self:onlineSoon(attempt + 1)
        end
    end
    UIManager:scheduleIn(ONLINE_RETRY_DELAYS[attempt], self.online_retry_task)
end

-- Manual "Sync now": everything, with the outcome on screen.
function AutoSync:syncEverythingNow()
    if not self:isConfigured() then
        self:showConnectChoices()
        return
    end
    NetworkMgr:runWhenConnected(function()
        self:syncSleepScreen()
        local InfoMessage = require("ui/widget/infomessage")
        local T = require("ffi/util").template
        local _ = require("cwng_l10n")
        local function afterQueue(ok, reason)
            if not ok and reason ~= "no book" and reason ~= "not connected" then
                UIManager:show(InfoMessage:new{
                    text = T(_("Could not send your reading to CWNG: %1"), require("CWNGSyncClient").plainReason(reason)),
                    timeout = 5,
                })
            end
            if self:hasCurrentDocument() then
                self:getProgress(false, false)
                if self.settings.sync_annotations then self:syncAnnotations(false) end
            end
            self:syncDeviceCapabilities(false, false)
            self:collectDeliveries(false, false)
            if self:libraryEnabled() then
                self:syncLibrary({ force = true, interactive = true })
            elseif ok then
                UIManager:show(InfoMessage:new{ text = _("Synced with CWNG."), timeout = 2 })
            end
        end
        if self:hasCurrentDocument() then
            self:queueOpenBook(true, afterQueue, nil, true)
        else
            self:flushPending(afterQueue, true)
        end
    end)
end

return AutoSync
