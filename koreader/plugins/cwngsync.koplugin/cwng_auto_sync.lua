--[[
Automatic sync around reading, without a "sync now" button and without
turning Wi-Fi on behind the reader's back: only the reader's own choice
(wifi_to_send) lets it. Mixed into the CWNGSync plugin class by main.lua.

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
local Reach = require("server_reach")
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
local WIFI_RETRY_INTERVAL = 10 * 60

-- One delivery run at a time, whichever plugin instance (library or reader)
-- started it.
-- started_at: file -> the saved place its new copy was given.
local shared = { plugin = nil, started_at = {} }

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

local ACCOUNT_QUEUES = "cwngsync_account_queues"

function AutoSync:readPending()
    local owner = self:accountOwner()
    local accounts = G_reader_settings:readSetting(ACCOUNT_QUEUES) or {}
    local legacy = G_reader_settings:readSetting(PENDING_KEY)
    if type(legacy) == "table" and self:isConfigured() then
        for document, entry in pairs(legacy) do
            local key = entry.owner or owner
            accounts[key] = accounts[key] or {}
            entry.owner = key
            accounts[key][document] = accounts[key][document] or entry
        end
        G_reader_settings:saveSetting(ACCOUNT_QUEUES, accounts)
        G_reader_settings:delSetting(PENDING_KEY)
        G_reader_settings:flush()
    end
    return accounts[owner] or {}
end

function AutoSync:writePending(queue)
    local accounts = G_reader_settings:readSetting(ACCOUNT_QUEUES) or {}
    accounts[self:accountOwner()] = next(queue) and queue or nil
    G_reader_settings:saveSetting(ACCOUNT_QUEUES, accounts)
    G_reader_settings:flush()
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

-- A re-render can report the same locator multiple times without new reading.
-- A time from before 2000 or after now was read off a clock that has been
-- corrected since (a flat battery, the first Wi-Fi), so it starts over.
function AutoSync:observePosition(progress, now)
    local seen = self.position_observed_at
    if self.observed_progress ~= progress or seen < 946684800 or seen > now then
        self.observed_progress = progress
        self.position_observed_at = now
    end
    return self.position_observed_at
end

-- KOReader announces a move before it updates the position it reports: on the
-- next tick for a page turn, when the scrolling stops for a scroll. The new
-- position is read then and keeps the time of the last move.
function AutoSync:observeMove()
    local document = self.ui and self.ui.document
    if not document then return end
    self.moved_at = os.time()
    if self.move_pending then return end
    self.move_pending = true
    local function readPosition()
        if UIManager.currently_scrolling and self.ui.document == document then
            return UIManager:scheduleIn(0.5, readPosition)
        end
        self.move_pending = nil
        if self.ui.document ~= document or not self:hasCurrentDocument() then return end
        local ok, progress = pcall(self.getLastProgress, self)
        if ok and progress ~= nil then self:observePosition(tostring(progress), self.moved_at) end
    end
    UIManager:nextTick(readPosition)
end

-- Fetch the place read elsewhere, unless this book's own has not gone out:
-- until it has, the server's is the older one.
function AutoSync:pullAfterPush(interactive)
    local entry = self:readPending()[self:getDocumentDigest() or ""]
    if entry and entry.progress ~= nil and entry.percentage ~= nil then return end
    self:getProgress(false, false, interactive)
end

-- The place read elsewhere may be newer than the one this book just opened or
-- woke at, and the server has not answered yet. Wi-Fi is often still coming
-- back then, and the first request after it does can fail, so the question
-- stays open until one is answered (#1114).
function AutoSync:askForPlace()
    if not self.settings.auto_sync or not self:hasCurrentDocument() then return end
    local ok, progress = pcall(self.getLastProgress, self)
    self.place_unanswered = { progress = ok and progress or nil }
    self:askForPlaceSoon()
end

-- True when pages were turned while the answer was on its way: moving the
-- reader without asking would then take the page from under them.
function AutoSync:placeAnswered()
    local asked = self.place_unanswered
    self.place_unanswered = nil
    shared.place_gave_up_at = nil
    if not asked or asked.progress == nil then return false end
    local ok, progress = pcall(self.getLastProgress, self)
    return ok and Pending.movedSince(tostring(asked.progress), progress)
end

function AutoSync:askForPlaceSoon(attempt)
    attempt = attempt or 1
    -- A try can hold the screen for two seconds. On a Wi-Fi the server can't be
    -- reached from, one round of them is enough for a while.
    local gave_up_at, now = shared.place_gave_up_at, os.time()
    if gave_up_at and now >= gave_up_at and now - gave_up_at < WIFI_RETRY_INTERVAL then return end
    if self.place_retry_task then UIManager:unschedule(self.place_retry_task) end
    self.place_retry_task = function()
        self.place_retry_task = nil
        if not self.place_unanswered then return end
        local asked = NetworkMgr:isConnected()
        self:askForPlaceNow()
        if attempt < #ONLINE_RETRY_DELAYS then return self:askForPlaceSoon(attempt + 1) end
        if asked and self.place_unanswered then shared.place_gave_up_at = os.time() end
    end
    UIManager:scheduleIn(ONLINE_RETRY_DELAYS[attempt], self.place_retry_task)
end

function AutoSync:askForPlaceNow()
    if not self.place_unanswered or not self.settings.auto_sync or not self:isConfigured()
            or not NetworkMgr:isConnected() then return end
    self:flushPending(function()
        if self.place_unanswered and self:hasCurrentDocument() then self:pullAfterPush() end
    end)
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
    local now = os.time()
    -- Sync now, sleep and close can all recapture a position long after it
    -- was read. Use the first observation of this locator until it changes.
    local locator = tostring(progress)
    local observed_at = self:observePosition(locator, now)
    local entry = {
        document = digest,
        file = self:getCurrentDocumentFile(),
        progress = locator,
        percentage = percentage,
        captured_at = explicit and now or observed_at,
        queued_at = now,
        explicit = explicit or nil,
        status = Pending.statusToSend(summary.status,
            doc_settings and doc_settings:readSetting(PUSHED_STATUS_KEY)),
    }
    local inherited = self.inherited_read_status
    if inherited and inherited.file == entry.file then
        if inherited.status == summary.status then
            entry.status = nil
        else
            self.inherited_read_status = nil
        end
    end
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
    entry = Pending.trimUnmoved(entry, moved)
    if entry and entry.progress ~= nil then
        entry.content_digest = SyncLogic.progressContentDigest(self, digest)
    end
    return entry, digest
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
    self.opened_at_start = self:onFirstPage()
    self.observed_progress = nil
    self.position_observed_at = nil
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
    Pending.record(queue, entry)
    self:writePending(queue)
    if entry.progress ~= nil then self.opened_at_start = false end
    return true, nil, entry.document
end

function AutoSync:onFirstPage()
    local ok, page = pcall(function() return self.ui:getCurrentPage() end)
    return ok and tonumber(page) ~= nil and tonumber(page) <= 1
end

-- Whether the open book holds reading that a place from the server could
-- undo. A copy opened on its first page does not, and the pages turned
-- before the server answers do not change that. Reading that was sent does.
function AutoSync:openBookHasOwnPlace()
    return not (self.opened_at_start or self:onFirstPage())
end

-- A copy that has just arrived opens at the place the account last read,
-- as the copy it replaces did. Without this it opens on page 1, and the first
-- pages turned in it, offline perhaps, become the newest place (#2501).
-- A place kept here, a finished book and a place this engine can't resolve
-- are left alone; opening the book online still offers what the server has.
function AutoSync:startCopyAtSavedPlace(file)
    if not self.settings.auto_sync or not self:isConfigured() then return end
    if self.settings.sync_forward == self.SYNC_STRATEGY.DISABLE then return end
    local placed, err = pcall(function()
        if self:wasReadHere(file) then return end
        local summary = DocSettings:open(file):readSetting("summary")
        if summary and summary.status == "complete" then return end
        local digest = self:getDocumentDigest(file)
        if not digest then return end
        local function place(progress, percentage)
            percentage = tonumber(percentage)
            if progress == nil or not percentage or percentage <= 0 or percentage >= 1 then return end
            self:applyProgressToBook(file, progress, percentage)
            shared.started_at[file] = tostring(progress)
        end
        -- Read here in another copy and not sent yet: newer than the server's.
        local waiting = self:readPending()[digest]
        if waiting and waiting.progress ~= nil and waiting.percentage ~= nil then
            return place(waiting.progress, waiting.percentage)
        end
        self:newSyncClient():get_progress(self.settings.username, self.settings.password,
            digest, Device.model, self.device_id, function(ok, body)
                body = ok and decodeBody(body)
                local remote = SyncLogic.resolveRemotePosition(body)
                if remote.kind == "locator" then place(remote.progress, remote.percentage) end
            end, true, SyncLogic.progressContentDigest(self, digest, file))
    end)
    if not placed then logger.warn("CWNGSync: could not place a new copy", file, err) end
end

-- Whether a new copy of `file` was started at this very place.
function AutoSync:startedAt(file, progress)
    return progress ~= nil and shared.started_at[file] == tostring(progress)
end

-- Capture and deliver during normal use or on an explicit push.
function AutoSync:queueOpenBook(with_annotations, on_done, explicit, interactive)
    local captured, reason, document = self:recordOpenBook(with_annotations, explicit)
    if reason then
        if on_done then on_done(false, reason) end
    elseif NetworkMgr:isConnected() then
        self:flushPending(on_done and function(ok, why, superseded)
            if ok and superseded and superseded[document] then why = "newer position" end
            on_done(ok, why)
        end, interactive)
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

-- PocketBook's KOReader handles sleep and waking by itself and tells no
-- plugin (its device.lua replaces UIManager's Suspend and Resume handlers), so
-- the place read before the power button was pressed was never sent (#2972).
-- Wrap those two handlers to tell the plugin as well.
function AutoSync:installSleepHook()
    shared.plugin = self
    if not (Device.isPocketBook and Device:isPocketBook()) then return end
    local handlers = UIManager.event_handlers
    if type(handlers) ~= "table" or shared.sleep_hooked == handlers then return end
    local suspend, resume = handlers.Suspend, handlers.Resume
    if type(suspend) ~= "function" or type(resume) ~= "function" then return end
    shared.sleep_hooked = handlers
    handlers.Suspend = function(...)
        local plugin = shared.plugin
        if plugin then
            local ok, err = pcall(plugin.onSleepUnannounced, plugin)
            if not ok then logger.warn("CWNGSync: sleep hook failed", err) end
        end
        return suspend(...)
    end
    handlers.Resume = function(...)
        local result = resume(...)
        local plugin = shared.plugin
        if plugin and plugin.onResume then
            local ok, err = pcall(plugin.onResume, plugin)
            if not ok then logger.warn("CWNGSync: wake hook failed", err) end
        end
        return result
    end
end

-- The device is going to sleep and only this hook knows. Unlike KOReader's own
-- Suspend, nothing here turns Wi-Fi off afterwards, so the place can be sent the
-- way it is when a book closes.
function AutoSync:onSleepUnannounced()
    if not self.onSuspend then return end -- automatic sync is off
    self:pauseAutomaticSync()
    self:sendOpenBookOnClose()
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
function AutoSync:deliverPending(client, entry, done, isCurrent, inline, interactive)
    local s = {username = self.settings.username, password = self.settings.password}
    local steps = {}
    local settled = {}
    local function finish(ok, reason) done(ok, reason, settled) end
    local manual = interactive and not inline
    local timeouts = manual and client.INTERACTIVE_PROGRESS_TIMEOUTS or nil

    if entry.percentage ~= nil and entry.progress ~= nil then
        steps[#steps + 1] = function(continue)
            client:get_progress(s.username, s.password, entry.document, Device.model, self.device_id, function(ok, body, reason)
                if isCurrent and not isCurrent() then return end
                if not ok and reason ~= "HTTP 404" then return finish(false, reason) end
                local remote = ok and decodeBody(body) or nil
                local send, read_at = Pending.shouldSendProgress(entry, remote, self.device_id, os.time())
                if not send then
                    logger.info("CWNGSync: newer position from another device; not sending the queued one")
                    settled.progress, settled.superseded = true, entry.explicit
                    return continue()
                end
                client:update_progress(s.username, s.password, entry.document, entry.progress,
                    entry.percentage, Device.model, self.device_id, function(sent, answer, send_reason)
                        if isCurrent and not isCurrent() then return end
                        answer = decodeBody(answer)
                        if sent and type(answer) == "table" and answer.accepted == false then
                            settled.superseded = entry.explicit -- another device reported in between
                        end
                        if sent or isFinalRefusal(send_reason) then
                            settled.progress = true
                            return continue()
                        end
                        if manual and SyncLogic.isTimeoutReason(send_reason) then
                            Reach.tryNow()
                            local checked, check_err = pcall(client.get_progress,
                                client, s.username, s.password, entry.document,
                                Device.model, self.device_id, function(pull_ok, pull_body)
                                    if isCurrent and not isCurrent() then return end
                                    pull_body = pull_ok and decodeBody(pull_body) or nil
                                    if pull_ok and SyncLogic.serverHasPushedProgress(
                                            pull_body, entry.progress, entry.percentage, self.device_id) then
                                        settled.progress = true
                                        return continue()
                                    end
                                    finish(false, send_reason)
                                end, inline, entry.content_digest, timeouts)
                            if not checked then
                                logger.warn("CWNGSync: timeout check failed", check_err)
                                finish(false, send_reason)
                            end
                            return
                        end
                        finish(false, send_reason)
                    end, read_at, inline, entry.content_digest, timeouts)
            end, inline, entry.content_digest, timeouts)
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
    if document and NetworkMgr:isConnected() then self:sendNow(document) end
end

-- Send one book's place and read status before returning. False when the
-- server did not take them.
function AutoSync:sendNow(document)
    local entry = self:readPending()[document]
    if not entry or (entry.owner ~= nil and entry.owner ~= self:accountOwner()) then return true end
    if not entry.status and (entry.progress == nil or entry.percentage == nil) then return true end

    local sent = false
    local delivered, err = pcall(function()
        self:deliverPending(self:newSyncClient(), entry, function(ok, reason, settled)
            sent = ok
            local current = self:readPending()
            if Pending.settle(current, document, entry, settled) then self:writePending(current) end
            if not ok then logger.info("CWNGSync: queued sync kept for later:", reason) end
        end, nil, true)
    end)
    if not delivered then logger.warn("CWNGSync: queued sync failed", err) end
    return sent
end

-- The book is closing, perhaps because the device is being turned off and
-- KOReader quits right after this. So its place goes out before anything that
-- waits for a next tick (highlights, other books).
function AutoSync:sendOpenBookOnClose()
    local _, _, document = self:recordOpenBook(true)
    if not NetworkMgr:isConnected() then
        if not (document and self:readPending()[document]) then return end
        -- A connection still coming up from a few pages ago is waited for, not
        -- taken for a failed one: this may be the last chance (#2972).
        if not (self:connectionUnderway() or self:mayTurnOnWifi()) then return end
        self:connectAndWait()
        if not NetworkMgr:isConnected() then return end
        shared.wifi_tried_at = nil
    end
    if document and not self:sendNow(document) then return end
    self:flushPending()
end

-- A few page turns have passed.
function AutoSync:sendOpenBookWhileReading()
    self:queueOpenBook(false)
    if NetworkMgr:isConnected() or next(self:readPending()) == nil or not self:mayTurnOnWifi() then return end
    NetworkMgr:enableWifi(function()
        shared.wifi_tried_at = nil
        self:flushPending()
    end)
end

-- Some devices switch Wi-Fi off by themselves while a page is being read
-- (PocketBook, #2972). After a failed try, such as away from home, leave it
-- alone for a while instead of trying on every page turn and every close.
function AutoSync:mayTurnOnWifi()
    if not self.settings.wifi_to_send or not self:canTurnOnWifi() then return false end
    local now, tried_at = os.time(), shared.wifi_tried_at
    if tried_at and now >= tried_at and now - tried_at < WIFI_RETRY_INTERVAL then return false end
    shared.wifi_tried_at = now
    return true
end

-- KOReader is still bringing a connection up.
function AutoSync:connectionUnderway()
    return self.settings.wifi_to_send == true and self:canTurnOnWifi()
        and (NetworkMgr.pending_connection == true or NetworkMgr.pending_connectivity_check == true)
end

-- Android only opens its own settings screen, so there is nothing to offer.
function AutoSync:canTurnOnWifi()
    return Device:hasWifiToggle() and Device:hasSeamlessWifiToggle()
end

-- KOReader waits for a connection only if its own Wi-Fi setting is "turn on".
-- The reader chose that for this one purpose, so it holds just for this call.
function AutoSync:connectAndWait()
    local before = G_reader_settings:readSetting("wifi_enable_action")
    G_reader_settings:saveSetting("wifi_enable_action", "turn_on")
    local ok, err = pcall(NetworkMgr.goOnlineToRun, NetworkMgr, function() end)
    if before == nil then
        G_reader_settings:delSetting("wifi_enable_action")
    else
        G_reader_settings:saveSetting("wifi_enable_action", before)
    end
    if not ok then logger.warn("CWNGSync: could not turn Wi-Fi on", err) end
end

-- Deliver everything queued, one request at a time. on_done(ok, reason,
-- superseded): the last is the set of documents whose Push came too late,
-- because another device had read on.
function AutoSync:flushPending(on_done, interactive)
    local function finish(...)
        if on_done then on_done(...) end
    end
    if not self:isConfigured() then return finish(false, "not connected") end
    -- A run whose callbacks never came back (a request lost in a suspend)
    -- must not hold the queue forever.
    local owner, password = self:accountOwner(), self.settings.password
    local active = shared.flushing
    if active and active.owner == owner and active.password == password
            and os.time() - active.started_at < 120 then
        -- That run may be past what was just queued, so another follows it.
        if on_done then active.waiting[#active.waiting + 1] = on_done end
        if interactive then active.waiting_interactive = true end
        return
    end
    self:cancelPendingFlush()
    local queue = self:readPending()
    local dropped = Pending.dropOtherAccounts(queue, owner)
    if dropped > 0 then
        logger.info("CWNGSync: dropped", dropped, "unsent captures from a previous account")
        self:writePending(queue)
    end
    local documents = {}
    for document, entry in pairs(queue) do
        if type(entry) == "table" then documents[#documents + 1] = document end
    end
    if #documents == 0 then return finish(true) end
    if not NetworkMgr:isConnected() then return finish(false, "offline") end

    local run = { started_at = os.time(), owner = owner, password = password,
        waiting = {}, superseded = {} }
    shared.flushing = run
    local function finishRun(ok, reason)
        shared.flushing = nil
        finish(ok, reason, run.superseded)
        if #run.waiting == 0 and not run.waiting_interactive then return end
        self:flushPending(function(...)
            for _, done in ipairs(run.waiting) do done(...) end
        end, run.waiting_interactive)
    end
    local function isCurrent()
        if shared.flushing ~= run then return false end
        if self:accountOwner() ~= owner or self.settings.password ~= password then
            self:cancelPendingFlush()
            return false
        end
        return true
    end
    local client = self:newSyncClient()
    local index = 0
    local function nextEntry()
        if not isCurrent() then return end
        index = index + 1
        local document = documents[index]
        if not document then return finishRun(true) end
        local entry = queue[document]
        local delivered, err = pcall(self.deliverPending, self, client, entry, function(ok, reason, settled)
            if not isCurrent() then return end
            local current = self:readPending()
            -- After a failure, what did go out must not go out again.
            if Pending.settle(current, document, entry, not ok and settled or nil) then
                self:writePending(current)
            end
            if settled.superseded then run.superseded[document] = true end
            if not ok then
                logger.info("CWNGSync: queued sync kept for later:", reason)
                return finishRun(false, reason)
            end
            UIManager:nextTick(nextEntry)
        end, isCurrent, nil, interactive)
        if not delivered and isCurrent() then
            logger.warn("CWNGSync: queued sync failed", err)
            finishRun(false, tostring(err))
        end
    end
    run.next_entry = nextEntry
    nextEntry()
end

function AutoSync:cancelPendingFlush()
    if shared.flushing and shared.flushing.next_entry then
        UIManager:unschedule(shared.flushing.next_entry)
    end
    shared.flushing = nil
end

function AutoSync:pauseAutomaticSync()
    -- The next connection can deliver immediately, including after a brief drop.
    -- Callbacks from an interrupted flush must leave the queue for that run.
    shared.last_online = nil
    self:cancelPendingFlush()
    for _, key in ipairs({ "online_retry_task", "online_event_task", "place_retry_task" }) do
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

-- Preserve the outgoing reader's last change while its settings still own it.
function AutoSync:prepareConnectionChange()
    if self:isConfigured() then
        if self.settings.auto_sync then self:recordOpenBook(true) end
        self:readPending()
    end
    self:pauseAutomaticSync()
    self:recordOpenedPosition()
    self:recordOpenedAnnotations()
    local document = self:hasCurrentDocument() and self.ui.doc_settings
    if document then
        local summary = document:readSetting("summary") or {}
        self.inherited_read_status = { file = self:getCurrentDocumentFile(), status = summary.status }
    end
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
    if not force and shared.last_online and now - shared.last_online < ONLINE_DEBOUNCE then
        return self:askForPlaceNow()
    end
    shared.last_online = now
    local auto = self.settings.auto_sync
    local library = self:libraryEnabled()
    if not auto and not library then return end
    if self.place_unanswered then self:askForPlaceSoon() end
    self:syncSleepScreen(true)
    self:flushPending(function()
        if auto and self:hasCurrentDocument() then self:pullAfterPush() end
        if library then self:syncLibrary({}) end
        self:syncDeviceCapabilities(false, false)
        self:checkDeliveriesIfDue()
    end)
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
        elseif self.settings.auto_sync and next(self:readPending()) ~= nil and self:mayTurnOnWifi() then
            -- The device did not rejoin by itself and a place is still waiting:
            -- the reader asked for Wi-Fi to be turned on to send it.
            NetworkMgr:enableWifi(function()
                shared.wifi_tried_at = nil
                self:flushPending()
            end)
        end
    end
    UIManager:scheduleIn(ONLINE_RETRY_DELAYS[attempt], self.online_retry_task)
end

-- Manual "Sync now": everything, with the outcome on screen.
function AutoSync:syncEverythingNow()
    Reach.tryNow()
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
                -- The reader asked for this pull, so a recent automatic one
                -- (opening the book, a reconnect) must not swallow it.
                self.pull_timestamp = 0
                self:pullAfterPush(true)
                if self.settings.sync_annotations then self:syncAnnotations(false) end
            end
            self:syncDeviceCapabilities(false, false)
            self:collectDeliveries(false, false)
            if self:libraryEnabled() then
                self:syncLibrary({ force = true, interactive = true })
            else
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
