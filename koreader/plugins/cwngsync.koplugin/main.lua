-- Came with KOReader 2025.04, the oldest version this plugin runs on.
local new_enough, BookList = pcall(require, "ui/widget/booklist")
if not new_enough then return require("cwng_too_old") end
local ConfirmBox = require("ui/widget/confirmbox")
local Delivery = require("delivery")
local DeviceActions = require("device_actions")
local DeviceCollections = require("device_collections")
local DeviceIdentity = require("device_identity")
local Device = require("device")
local Dispatcher = require("dispatcher")
local Event = require("ui/event")
local InfoMessage = require("ui/widget/infomessage")
local Json = require("json")
local lfs = require("libs/libkoreader-lfs")
local Math = require("optmath")
local MultiInputDialog = require("ui/widget/multiinputdialog")
local NetworkMgr = require("ui/network/manager")
local PluginLoader = require("pluginloader")
local UIManager = require("ui/uimanager")
local WidgetContainer = require("ui/widget/container/widgetcontainer")
local logger = require("logger")
local md5 = require("ffi/sha2").md5
local random = require("random")
local Migration = require("migration")
local Reach = require("server_reach")
local SyncLogic = require("sync_logic")
local time = require("ui/time")
local util = require("util")
local ffiUtil = require("ffi/util")
local T = ffiUtil.template
local _ = require("cwng_l10n")
local bit = require("bit")
local AutoSync = require("cwng_auto_sync")
local Home = require("cwng_home")
local Library = require("cwng_library")
local LibraryRuntime = require("cwng_library_runtime")
local Setup = require("cwng_setup")
local SetupFlow = require("cwng_setup_flow")
local ServerCapabilities = require("server_capabilities")
local SleepScreen = require("sleep_screen")

-- A settings file copied from another e-reader carries that e-reader's ID.
local device_id_replaced = DeviceIdentity.settle(G_reader_settings, {
    isKindle = Device:isKindle(),
    isKobo = Device:isKobo(),
    model = Device.model,
}, md5, random.uuid)

local CWNGSync = WidgetContainer:extend{
    name = "cwngsync",
    settings_key = "cwngsync",
    title = _("Login to NextGen Server"),
    version = "4.1.128",  -- Plugin version mirrors CWNG release tag; keep in lockstep with _meta.lua

    push_timestamp = nil,
    pull_timestamp = nil,
    page_update_counter = nil,
    last_page = nil,
    last_page_turn_timestamp = nil,
    periodic_push_task = nil,
    periodic_push_scheduled = nil,

    settings = nil,
}

local SYNC_STRATEGY = {
    PROMPT  = 1,
    SILENT  = 2,
    DISABLE = 3,
}

CWNGSync.SYNC_STRATEGY = SYNC_STRATEGY

local DELIVERY_RECEIPTS_KEY = "cwngsync_delivery_receipts"


-- Debounce push/pull attempts
local API_CALL_DEBOUNCE_DELAY = time.s(25)

-- NOTE: This is used in a migration script by ui/data/onetime_migration,
--       which is why it's public.
CWNGSync.default_settings = {
    server = nil,
    username = nil,
    password = nil,
    -- Off until the device is connected through setup (which turns it on);
    -- it doesn't turn Wi-Fi on by itself, so there is nothing to nag about.
    auto_sync = false,
    -- Turn Wi-Fi on when the open book's place has to be sent.
    wifi_to_send = false,
    pages_before_update = nil,
    sync_forward = SYNC_STRATEGY.PROMPT,
    sync_backward = SYNC_STRATEGY.DISABLE,
    -- Highlight sync writes into the device's KoboReader.sqlite — opt-in,
    -- default off until the user explicitly enables it (Kobo only).
    sync_annotations = false,
    -- Existing devices keep matching file bytes unless explicitly changed.
    document_matching = "binary",
    -- The CWNG library folder (covers of every book in scope, downloaded on
    -- tap). Turned on by setup; an existing install keeps its folders.
    library_enabled = false,
    -- Notices while an automatic sync brings the library up to date.
    show_library_sync = false,
}

function CWNGSync:init()
    local can_start, migration_message = Migration.canStart(PluginLoader)
    if not can_start then
        logger.warn(Migration.BLOCKED_ERROR)
        UIManager:show(InfoMessage:new{
            text = migration_message,
        })
        -- PluginLoader:createPluginInstance wraps initialization in pcall.  An
        -- error here means no instance is recorded and therefore no reader,
        -- dispatcher, suspend, network, or annotation sync handler can run.
        error(Migration.BLOCKED_ERROR, 0)
    end

    self.push_timestamp = 0
    self.pull_timestamp = 0
    self.page_update_counter = 0
    self.last_page = -1
    self.last_page_turn_timestamp = 0
    self.periodic_push_scheduled = false

    -- Like AutoSuspend, we need an instance-specific task for scheduling/resource management reasons.
    self.periodic_push_task = function()
        if not self.periodic_push_scheduled then return end
        self.periodic_push_scheduled = false
        self.page_update_counter = 0
        -- Position only; highlights go when the book is closed or the device
        -- sleeps. Queued when offline, unless the reader lets this turn Wi-Fi on.
        self:sendOpenBookWhileReading()
    end

    local migrated_settings = Migration.migrateSettings(G_reader_settings)
    self.settings = migrated_settings
        or G_reader_settings:readSetting("cwngsync", self.default_settings)
    self.device_id = G_reader_settings:readSetting("device_id")
    if self.recoverSleepScreen and not self:recoverSleepScreen() then
        logger.warn("CWNGSync: sleep screen recovery requires a later successful storage write")
    end
    -- Persist before a later-initialized built-in plugin can schedule its
    -- startup pull. The next-tick check below also guards the live instance.
    self:checkBuiltinProgressSync()
    if device_id_replaced then
        device_id_replaced = false
        UIManager:nextTick(function()
            UIManager:show(InfoMessage:new{
                text = _("KOReader's settings on this e-reader were copied from another device, including its sync ID. This e-reader now has its own ID, so the server lists it as a separate device."),
            })
        end)
    end

    local CWNGSyncClient = require("CWNGSyncClient")
    CWNGSyncClient.plugin_version = self.version
    CWNGSyncClient.on_sign_in_refused = function() self:signInRefused() end

    self.ui.menu:registerToMainMenu(self)
    self:installOpenHook()
    pcall(self.finishInterruptedUpdate, self)
    self:installSelectionHook()
    self:installStatusHook()
    self:installSleepHook()
    self:installHomeButton()
    self:onDispatcherRegisterActions()
    self:registerEvents()
    -- All plugins have initialized by the next tick, so disable the live
    -- built-in handlers as well as persisting their setting.
    UIManager:nextTick(function() self:checkBuiltinProgressSync() end)
    if not self.ui.document then
        UIManager:nextTick(function() self:onLibraryShown() end)
    end
end

-- The file browser is up: finish a ready-made setup, offer to connect, or
-- bring the library up to date.
function CWNGSync:onLibraryShown()
    self:checkBuiltinProgressSync()
    if self:importSetupBundle() then return end
    if not self:isConfigured() then
        if not self:bundlePending() then self:maybeWelcome() end
        return
    end
    if self:homeEnabled() then self:showHome() end
    self:indexLibraryBooks()
    self:askAboutRefusedSignIn()
    if NetworkMgr:isConnected() then self:onDeviceOnline() end
end

-- The CWNG home stands in for the file browser while the library is on,
-- unless the reader turned it off (Advanced).
function CWNGSync:homeEnabled()
    return self:libraryEnabled() and self.settings.home_enabled ~= false
end

function CWNGSync:showHome()
    if not self:libraryEnabled() or self:hasActiveDocument() then return false end
    return Home.show(self) ~= nil
end

-- The file browser's home button brings the CWNG home back.
function CWNGSync:installHomeButton()
    local ok, FileManager = pcall(require, "apps/filemanager/filemanager")
    if not ok or FileManager._cwngsync_original_onHome then return end
    local original = FileManager.onHome
    FileManager._cwngsync_original_onHome = original
    FileManager.onHome = function(file_manager, ...)
        local result = original(file_manager, ...)
        local plugin = file_manager[CWNGSync.name]
        if plugin and plugin.homeEnabled and plugin:homeEnabled() then plugin:showHome() end
        return result
    end
end

function CWNGSync:getSyncPeriod()
    if not self.settings.auto_sync then
        return _("Not available")
    end

    local period = self.settings.pages_before_update
    if period and period > 0 then
        return period
    else
        return _("Never")
    end
end

local function getNameStrategy(type)
    if type == 1 then
        return _("Prompt")
    elseif type == 2 then
        return _("Auto")
    else
        return _("Disable")
    end
end

local function showSyncedMessage()
    UIManager:show(InfoMessage:new{
        text = _("Progress has been synchronized."),
        timeout = 3,
    })
end

local function promptLogin()
    UIManager:show(InfoMessage:new{
        text = _("Please login before using the progress synchronization feature."),
        timeout = 3,
    })
end

local function showSyncError()
    UIManager:show(InfoMessage:new{
        text = _("Something went wrong when syncing progress, please check your network connection and try again later."),
        timeout = 3,
    })
end

local function getBodyMessage(body, fallback)
    if type(body) == "table" then
        return body.message or fallback
    end
    if type(body) == "string" and body ~= "" then
        return body
    end
    return fallback
end

local function showNoBookMessage()
    UIManager:show(InfoMessage:new{
        text = _("No book is currently open to push progress for."),
        timeout = 3,
    })
end

local function ensureServerConfigured(server)
    if server and server ~= "" then
        return true
    end
    UIManager:show(InfoMessage:new{
        text = _("Please set the NextGen Server address first."),
        timeout = 3,
    })
    return false
end

local function validate(entry)
    if not entry then return false end
    if type(entry) == "string" then
        if entry == "" or not entry:match("%S") then return false end
    end
    return true
end

local function validateUser(user, pass)
    local error_message = nil
    local user_ok = validate(user)
    local pass_ok = validate(pass)
    if not user_ok and not pass_ok then
        error_message = _("invalid username and password")
    elseif not user_ok then
        error_message = _("invalid username")
    elseif not pass_ok then
        error_message = _("invalid password")
    end

    if not error_message then
        return user_ok and pass_ok
    else
        return user_ok and pass_ok, error_message
    end
end

-- Titles start with "CWNG: " so the actions stay together in KOReader's lists,
-- which mix every plugin's. The names are kept in people's gestures: don't
-- rename them.
function CWNGSync:onDispatcherRegisterActions()
    local function register(name, event, title, where)
        where.category, where.event, where.title = "none", event, "CWNG: " .. title
        Dispatcher:registerAction(name, where)
    end
    register("cwngsync_show_library", "CWNGSyncShowLibrary", _("Show my library"), { general = true })
    register("cwngsync_sync_now", "CWNGSyncSyncNow", _("Sync now"), { general = true })
    register("cwngsync_push_progress", "CWNGSyncPushProgress", _("Push progress from this device"), { reader = true })
    register("cwngsync_pull_progress", "CWNGSyncPullProgress", _("Pull progress from other devices"),
        { reader = true, separator = true })
end

function CWNGSync:onReaderReady()
    self:registerEvents()
    self.last_page = self.ui:getCurrentPage()
    self:recordOpenedPosition()
    self:recordOpenedAnnotations()
    -- A cloud book opened some way the open hook did not see.
    if self:rescueOpenedPlaceholder() then return end
    self:markOpened(self:getCurrentDocumentFile())
    if not self:isConfigured() then return end
    self:askForPlace()
    -- Only when already online: opening a book never asks for Wi-Fi.
    if self.settings.auto_sync and NetworkMgr:isConnected() then
        UIManager:nextTick(function()
            self:flushPending(function()
                self:pullAfterPush()
                if self.settings.sync_annotations then self:syncAnnotations(false) end
                -- Check for books sent from the website while reading.
                self:syncDeviceCapabilities(false, false)
                self:checkDeliveriesIfDue()
            end)
        end)
    end
end

-- From a gesture or another plugin's button, with a book open or not. An open
-- book is closed the way KOReader's own home action does it, which starts a
-- new file browser with its own copy of this plugin.
function CWNGSync:onCWNGSyncShowLibrary()
    if not self:libraryEnabled() then
        UIManager:show(InfoMessage:new{
            text = _("Your CWNG library is not shown on this device. Connect it, or turn the library on, in the CWNG menu."),
        })
        return true
    end
    if not self:hasActiveDocument() then
        self:showLibrary()
        return true
    end
    self.ui:onHome()
    local FileManager = require("apps/filemanager/filemanager")
    local plugin = FileManager.instance and FileManager.instance[CWNGSync.name]
    if plugin then plugin:showLibrary() end
    return true
end

function CWNGSync:onCWNGSyncSyncNow()
    self:syncEverythingNow()
    return true
end

function CWNGSync:chooseBooksFolder(touchmenu_instance)
    local library_folder = self:getLibraryRoot()
    local function moveTo(folder)
        local started, reason = self:setBooksFolder(folder, function(moved, left)
            if touchmenu_instance then touchmenu_instance:updateItems() end
            local text = T(_("Books you download are now kept in this folder:\n\n%1"), folder)
            if moved > 0 then
                text = text .. "\n\n" .. T(_("Books moved there: %1"), moved)
            end
            if left > 0 then
                text = text .. "\n\n" .. T(_("Books that could not be moved: %1. They stay where they were and can still be read."), left)
            end
            UIManager:show(InfoMessage:new{ text = text })
        end)
        if not started then
            UIManager:show(InfoMessage:new{ text = T(_("The folder was not changed: %1."), reason) })
        end
    end
    require("apps/filemanager/filemanagerutil").showChooseDialog(_("Folder for downloaded books:"), function(folder)
        if folder == self:getBooksFolder() then return end
        UIManager:show(ConfirmBox:new{
            text = T(_("Keep downloaded books in this folder?\n\n%1\n\nBooks already on this device move there, together with your highlights and your place in them."), folder),
            ok_text = _("Move"),
            ok_callback = function() moveTo(folder) end,
        })
    end, self:getBooksFolder(), library_folder)
end

local function hostOf(server)
    return (server or ""):match("^https?://([^/]+)") or server or ""
end

function CWNGSync:addToMainMenu(menu_items)
    menu_items.cwng_progress_sync = {
        text = _("CWNG library"),
        sorting_hint = "tools",
        sub_item_table = {
            {
                text_func = function()
                    if self:isConfigured() then
                        return T(_("Connected: %1 at %2"), self.settings.username, hostOf(self.settings.server))
                    end
                    return _("Connect this device")
                end,
                keep_menu_open = true,
                callback = function(touchmenu_instance)
                    if self:isConfigured() then
                        UIManager:show(InfoMessage:new{
                            text = T(_("This device reads the CWNG library of %1 at %2.\n\nTo use another account, choose Disconnect this device first."),
                                self.settings.username, self.settings.server),
                        })
                    else
                        -- Connecting ends on the library home; this menu,
                        -- still saying "Connect", must not stay on top of it.
                        if touchmenu_instance then touchmenu_instance:closeMenu() end
                        self:showConnectChoices()
                    end
                end,
            },
            {
                text = _("Sync now"),
                enabled_func = function() return self:isConfigured() end,
                callback = function() self:syncEverythingNow() end,
            },
            {
                text = _("Show my library"),
                enabled_func = function()
                    return self:libraryEnabled() and not self:hasActiveDocument()
                end,
                callback = function() self:showLibrary() end,
                separator = true,
            },
            {
                text = _("Show my CWNG library on this device"),
                help_text = _([[Every book in your CWNG library appears here with its cover, or only the books on the shelves you chose for e-readers on the website (the same choice your Kobo uses). Tap a book to download and open it.]]),
                enabled_func = function() return self:isConfigured() end,
                checked_func = function() return self.settings.library_enabled == true end,
                callback = function()
                    self.settings.library_enabled = not self.settings.library_enabled
                    if self.settings.library_enabled then
                        -- A reader turning this on already has KOReader set up
                        -- (a home folder, another home-screen plugin): that is
                        -- theirs, so only the library is shown (#2329).
                        self:showLibrary()
                        self:syncLibrary({ force = true, interactive = true })
                    else
                        Home.closeFor(self.ui)
                        self:restoreReaderDefaults()
                    end
                end,
            },
            {
                text_func = function()
                    local folder = self:libraryEnabled() and self:getBooksFolder()
                    if folder and folder ~= self:getLibraryRoot() then
                        return T(_("Folder for downloaded books: %1"), folder:match("[^/]+$") or folder)
                    end
                    return _("Folder for downloaded books")
                end,
                help_text = _([[Where the books you download, and those sent from the website, are kept. Normally they share a folder with the covers of books you have not downloaded. With a folder of your own choice, only real books are in it, each with the folder KOReader keeps your highlights in, so a sync tool or another app can use them. On a Kobo, books in an ordinary folder also appear on the Kobo's own home screen.]]),
                enabled_func = function() return self:libraryEnabled() and not self:hasActiveDocument() end,
                keep_menu_open = true,
                callback = function(touchmenu_instance) self:chooseBooksFolder(touchmenu_instance) end,
            },
            {
                text = _("Sync reading automatically"),
                help_text = _([[Your position, read status and highlights are sent when you close a book or the device sleeps, and brought in whenever the device is online. Wi-Fi is not turned on for this unless you allow it below; anything waiting goes the next time it is on.]]),
                checked_func = function() return self.settings.auto_sync end,
                callback = function()
                    self.settings.auto_sync = not self.settings.auto_sync
                    self:registerEvents()
                    if not(self:hasActiveDocument()) then
                        return
                    end
                    if self.settings.auto_sync then
                        -- Since we will update the progress when closing the document,
                        -- pull the current progress now so as not to silently overwrite it.
                        if NetworkMgr:isConnected() then self:pullAfterPush() end
                    else
                        -- Since we won't update the progress when closing the document,
                        -- send the current progress now so as not to lose it.
                        self:queueOpenBook(true)
                    end
                end,
            },
            {
                text = _("Turn on Wi-Fi to send my place"),
                help_text = _([[For devices that switch Wi-Fi off while you read, such as PocketBook. Wi-Fi is turned on when you close a book or turn the device off with a book open, and after the number of pages set under Advanced, so your place is there when you pick up another device. It uses more battery. Away from your network, closing a book can wait up to 30 seconds (tap to skip); after that Wi-Fi is left alone for ten minutes.]]),
                enabled_func = function() return self.settings.auto_sync and self:canTurnOnWifi() end,
                checked_func = function() return self.settings.wifi_to_send == true end,
                callback = function() self.settings.wifi_to_send = not self.settings.wifi_to_send end,
            },
            {
                text = _("Include highlights and notes"),
                checked_func = function() return self.settings.sync_annotations end,
                callback = function()
                    self.settings.sync_annotations = not self.settings.sync_annotations
                end,
                separator = true,
            },
            {
                text = _("Advanced"),
                sub_item_table = self:getAdvancedMenuItems(),
            },
            {
                text = _("Disconnect this device"),
                enabled_func = function() return self:isConfigured() end,
                keep_menu_open = true,
                callback = function(touchmenu_instance)
                    UIManager:show(ConfirmBox:new{
                        text = _("Disconnect this device from CWNG? Downloaded books stay on it; covers of books you have not downloaded stay until you connect again."),
                        ok_text = _("Disconnect"),
                        ok_callback = function()
                            self:disconnect()
                            if touchmenu_instance then touchmenu_instance:updateItems() end
                        end,
                    })
                end,
            },
            {
                text = T(_("Plugin version: %1"), self.version),
                keep_menu_open = true,
                callback = function()
                    UIManager:show(InfoMessage:new{
                        text = T(_("CWNG library plugin\nVersion: %1\n\nKeeps this device's library, reading position, read status and highlights in step with Calibre-Web NextGen."), self.version),
                    })
                end,
            },
        }
    }
end

-- The manual controls from before the library existed, for troubleshooting.
function CWNGSync:getAdvancedMenuItems()
    return {
            {
                text = _("Start on the library home"),
                help_text = _([[Show your books by Reading, Recent, Shelves, Authors and Series instead of KOReader's file browser. The file browser is always one tap away (menu, Browse files).]]),
                enabled_func = function() return self:libraryEnabled() end,
                checked_func = function() return self.settings.home_enabled ~= false end,
                callback = function()
                    if self.settings.home_enabled == false then
                        self.settings.home_enabled = nil
                    else
                        self.settings.home_enabled = false
                        Home.closeFor(self.ui)
                    end
                end,
            },
            {
                text = _("Show every cover at the same size"),
                help_text = _([[Stretches the covers on the library home to the shape of a book, so the rows line up. Only the picture on screen changes; your books and their covers stay as they are.]]),
                enabled_func = function() return self:libraryEnabled() and self.settings.home_enabled ~= false end,
                checked_func = function() return self.settings.even_covers == true end,
                callback = function()
                    self.settings.even_covers = not self.settings.even_covers
                    Home.refreshShown()
                end,
            },
            {
                text = _("Show progress of automatic library syncs"),
                help_text = _([[A short notice while new books are added in the background, such as "Adding books to your library: 18 of 60". Sync now always shows it.]]),
                enabled_func = function() return self:libraryEnabled() end,
                checked_func = function() return self.settings.show_library_sync == true end,
                callback = function() self.settings.show_library_sync = not self.settings.show_library_sync end,
            },
            {
                text = _("Set NextGen Server"),
                keep_menu_open = true,
                callback = function(menu)
                    menu:onInput{
                        -- @translators Server address defined by user for progress sync.
                        title = _("NextGen Server Address"),
                        input = self.settings.server or "https://",
                        callback = function(input)
                            self:setServer(input)
                            menu:updateItems()
                        end,
                    }
                end,
            },
            {
                text_func = function()
                    return self.settings.password and (_("Logout"))
                        or _("Login")
                end,
                keep_menu_open = true,
                callback_func = function()
                    if self.settings.password then
                        return function(menu)
                            self:logout(menu)
                        end
                    else
                        return function(menu)
                            self:login(menu)
                        end
                    end
                end,
                separator = true,
            },
            {
                text = _("Document matching method"),
                help_text = _([[Binary matches file contents. Filename matches the exact name, including its extension, without reading file contents. Use Filename for sideloaded copies whose bytes changed during conversion or metadata editing, keeping the same library or download name. Renamed files will not match; different books with identical names can match each other. Already queued updates keep the identity they were captured with.]]),
                sub_item_table = {
                    {
                        text = _("Binary: match file contents"),
                        radio = true,
                        checked_func = function() return self.settings.document_matching ~= "filename" end,
                        callback = function() self:setDocumentMatching("binary") end,
                    },
                    {
                        text = _("Filename: match exact names"),
                        radio = true,
                        checked_func = function() return self.settings.document_matching == "filename" end,
                        callback = function() self:setDocumentMatching("filename") end,
                    },
                },
            },
            {
                text_func = function()
                    return T(_("Periodically sync every # pages (%1)"), self:getSyncPeriod())
                end,
                enabled_func = function() return self.settings.auto_sync end,
                keep_menu_open = true,
                callback = function(touchmenu_instance)
                    local SpinWidget = require("ui/widget/spinwidget")
                    local items = SpinWidget:new{
                        text = _([[This value determines how many page turns it takes to update book progress.
If set to 0, updating progress based on page turns will be disabled.]]),
                        value = self.settings.pages_before_update or 0,
                        value_min = 0,
                        value_max = 999,
                        value_step = 1,
                        value_hold_step = 10,
                        ok_text = _("Set"),
                        title_text = _("Number of pages before update"),
                        default_value = 0,
                        callback = function(spin)
                            self:setPagesBeforeUpdate(spin.value)
                            if touchmenu_instance then touchmenu_instance:updateItems() end
                        end
                    }
                    UIManager:show(items)
                end,
                separator = true,
            },
            {
                text = _("Sync behavior"),
                sub_item_table = {
                    {
                        text_func = function()
                            -- NOTE: With an up-to-date Sync server, "forward" means *newer*, not necessarily ahead in the document.
                            return T(_("Sync to a newer state (%1)"), getNameStrategy(self.settings.sync_forward))
                        end,
                        sub_item_table = {
                            {
                                text = _("Silently"),
                                checked_func = function()
                                    return self.settings.sync_forward == SYNC_STRATEGY.SILENT
                                end,
                                callback = function()
                                    self:setSyncForward(SYNC_STRATEGY.SILENT)
                                end,
                            },
                            {
                                text = _("Prompt"),
                                checked_func = function()
                                    return self.settings.sync_forward == SYNC_STRATEGY.PROMPT
                                end,
                                callback = function()
                                    self:setSyncForward(SYNC_STRATEGY.PROMPT)
                                end,
                            },
                            {
                                text = _("Never"),
                                checked_func = function()
                                    return self.settings.sync_forward == SYNC_STRATEGY.DISABLE
                                end,
                                callback = function()
                                    self:setSyncForward(SYNC_STRATEGY.DISABLE)
                                end,
                            },
                        }
                    },
                    {
                        text_func = function()
                            return T(_("Sync to an older state (%1)"), getNameStrategy(self.settings.sync_backward))
                        end,
                        sub_item_table = {
                            {
                                text = _("Silently"),
                                checked_func = function()
                                    return self.settings.sync_backward == SYNC_STRATEGY.SILENT
                                end,
                                callback = function()
                                    self:setSyncBackward(SYNC_STRATEGY.SILENT)
                                end,
                            },
                            {
                                text = _("Prompt"),
                                checked_func = function()
                                    return self.settings.sync_backward == SYNC_STRATEGY.PROMPT
                                end,
                                callback = function()
                                    self:setSyncBackward(SYNC_STRATEGY.PROMPT)
                                end,
                            },
                            {
                                text = _("Never"),
                                checked_func = function()
                                    return self.settings.sync_backward == SYNC_STRATEGY.DISABLE
                                end,
                                callback = function()
                                    self:setSyncBackward(SYNC_STRATEGY.DISABLE)
                                end,
                            },
                        }
                    },
                },
                separator = true,
            },
            {
                text = _("Push progress from this device now") .. self:statusTextIfActionUnavailable(),
                enabled_func = function()
                    return self.settings.password ~= nil and self:hasActiveDocument()
                end,
                callback = function()
                    self:pushNow()
                end,
            },
            {
                text = _("Pull progress from other devices now") .. self:statusTextIfActionUnavailable(),
                enabled_func = function()
                    return self.settings.password ~= nil and self:hasActiveDocument()
                end,
                callback = function()
                    self:getProgress(true, true)
                end,
                separator = true,
            },
            {
                text = _("Report books on this device now"),
                enabled_func = function()
                    return self.settings.password ~= nil
                end,
                callback = function()
                    self:reportInventory(true, true)
                end,
                separator = true,
            },
            {
                text = _("Collect books queued for this device now"),
                enabled_func = function()
                    return self.settings.password ~= nil
                end,
                callback = function()
                    self:syncDeviceCapabilities(true, true)
                    self:collectDeliveries(true, true)
                end,
                separator = true,
            },
            {
                text = _("Sync highlights now") .. self:statusTextIfActionUnavailable(),
                enabled_func = function()
                    return self.settings.sync_annotations and self.settings.password ~= nil and self:hasActiveDocument()
                end,
                callback = function()
                    self:syncAnnotations(true)
                end,
            },
    }
end

function CWNGSync:hasActiveDocument()
    return (self.ui and self.ui.document) ~= nil
end

function CWNGSync:statusTextIfActionUnavailable()
    local missingPasswordNotice = not(self.settings.password ~= nil) and _(" (Password Not Set)")
    local inactiveDocumentNotice = not(self:hasActiveDocument()) and _(" (No Active Document)")
    return missingPasswordNotice or inactiveDocumentNotice or ""
end

function CWNGSync:setPagesBeforeUpdate(pages_before_update)
    self.settings.pages_before_update = pages_before_update > 0 and pages_before_update or nil
end

function CWNGSync:setServer(server)
    logger.dbg("CWNGSync: Setting server to:", server)
    local normalized = server ~= "" and Setup.normalizeServer(server) or nil
    if server ~= "" and not normalized then
        UIManager:show(InfoMessage:new{
            text = T(_("%1 is not a server address. Type it like books.example.com or http://192.168.1.20:8083."), server),
        })
        return
    end
    if normalized == self.settings.server then return end
    if self.restoreSleepScreen and not self:restoreSleepScreen() then return end
    self:prepareConnectionChange()
    self.settings.username, self.settings.password = nil, nil
    ServerCapabilities.remember(self.settings, nil)
    self.settings.server = normalized
    self.last_typed_server = normalized
    G_reader_settings:saveSetting(self.settings_key, self.settings)
    G_reader_settings:flush()
    self:registerEvents()
    self:checkBuiltinProgressSync()
    if normalized then self:showConnectChoices() end
end

function CWNGSync:checkBuiltinProgressSync()
    local ok, err = pcall(function()
        require("builtin_sync_guard").check{
            server = self.settings.server,
            share_place_gates = ServerCapabilities.gatesEnforced(self.settings),
            reader_settings = G_reader_settings,
            builtin = PluginLoader:getPluginInstance("kosync"),
            open_settings = function()
                return require("luasettings"):open(require("datastorage"):getSettingsDir() .. "/kosync.lua")
            end,
            unschedule = function(task) UIManager:unschedule(task) end,
            notice = function()
                UIManager:show(InfoMessage:new{
                    text = _("Automatic Progress sync was turned off for this server. CWNG sync handles your place and respects Share my place; Progress sync cannot identify this device when pulling. Manual Progress sync still pulls the shared place."),
                })
            end,
        }
    end)
    if not ok then logger.warn("CWNGSync: could not check built-in Progress sync", err) end
end

function CWNGSync:setSyncForward(strategy)
    self.settings.sync_forward = strategy
end

function CWNGSync:setSyncBackward(strategy)
    self.settings.sync_backward = strategy
end

-- on_credentials(username, password), when given, receives the typed sign-in
-- instead of the plain login (setup uses it to connect the whole device).
function CWNGSync:login(menu, on_credentials)
    Reach.tryNow()
    if NetworkMgr:willRerunWhenOnline(function() self:login(menu, on_credentials) end) then
        return
    end

    local dialog
    dialog = MultiInputDialog:new{
        title = self.title,
        fields = {
            {
                text = self.settings.username,
                hint = "username",
            },
            {
                hint = "password",
                text_type = "password",
            },
        },
        buttons = {
            {
                {
                    text = _("Cancel"),
                    id = "close",
                    callback = function()
                        UIManager:close(dialog)
                    end,
                },
                {
                    text = _("Login"),
                    callback = function()
                        local username, password = unpack(dialog:getFields())
                        username = util.trim(username)
                        local ok, err = validateUser(username, password)
                        if not ok then
                            UIManager:show(InfoMessage:new{
                                text = T(_("Cannot login: %1"), err),
                                timeout = 2,
                            })
                        else
                            UIManager:close(dialog)
                            UIManager:scheduleIn(0.5, function()
                                if on_credentials then
                                    on_credentials(username, password)
                                else
                                    self:doLogin(username, password, menu)
                                end
                            end)
                            UIManager:show(InfoMessage:new{
                                text = _("Logging in. Please wait…"),
                                timeout = 1,
                            })
                        end
                    end,
                },
            },
        },
    }
    UIManager:show(dialog)
    dialog:onShowKeyboard()
end

function CWNGSync:doLogin(username, password, menu)
    Reach.tryNow()
    if not ensureServerConfigured(self.settings.server) then
        return
    end
    local CWNGSyncClient = require("CWNGSyncClient")
    local client = CWNGSyncClient:new{
        service_url = self.settings.server .. "/kosync",
        service_spec = self.path .. "/api.json"
    }
    Device:setIgnoreInput(true)
    local ok, status, body, reason = pcall(client.authorize, client, username, password)
    if ok and not status and reason == nil then
        ServerCapabilities.remember(self.settings, body)
        G_reader_settings:saveSetting(self.settings_key, self.settings)
        self:checkBuiltinProgressSync()
    end
    if not ok then
        if status then
            UIManager:show(InfoMessage:new{
                text = _("An error occurred while logging in:") ..
                    "\n" .. status,
            })
        else
            UIManager:show(InfoMessage:new{
                text = _("An unknown error occurred while logging in."),
            })
        end
        Device:setIgnoreInput(false)
        return
    elseif status then
        if username ~= self.settings.username and self.restoreSleepScreen and not self:restoreSleepScreen() then
            Device:setIgnoreInput(false)
            return
        end
        if username ~= self.settings.username or password ~= self.settings.password then
            self:prepareConnectionChange()
        end
        self.settings.username = username
        self.settings.password = password
        self:signInAccepted()
        ServerCapabilities.remember(self.settings, body)
        G_reader_settings:saveSetting(self.settings_key, self.settings)
        G_reader_settings:flush()
        self:registerEvents()
        self:checkBuiltinProgressSync()
        self:onlineSoon()
        if menu then
            menu:updateItems()
        end
        UIManager:show(InfoMessage:new{
            text = _("Logged in to NextGen server."),
        })
    else
        UIManager:show(InfoMessage:new{
            text = getBodyMessage(body, _("Unknown server error")),
        })
    end
    Device:setIgnoreInput(false)
end

function CWNGSync:logout(menu)
    if self.restoreSleepScreen and not self:restoreSleepScreen() then return end
    self:prepareConnectionChange()
    self.settings.password = nil
    ServerCapabilities.remember(self.settings, nil)
    G_reader_settings:saveSetting(self.settings_key, self.settings)
    self:registerEvents()
    self:checkBuiltinProgressSync()
    if menu then
        menu:updateItems()
    end
end

function CWNGSync:getLastPercent()
    if self.ui.document.info.has_pages then
        return Math.roundPercent(self.ui.paging:getLastPercent())
    else
        return Math.roundPercent(self.ui.rolling:getLastPercent())
    end
end

function CWNGSync:getLastProgress()
    if self.ui.document.info.has_pages then
        return self.ui.paging:getLastProgress()
    else
        return self.ui.rolling:getLastProgress()
    end
end

function CWNGSync:hasCurrentDocument()
    return self.ui and self.ui.document ~= nil
end

function CWNGSync:getCurrentDocumentFile()
    if self.view and self.view.document and self.view.document.file then
        return self.view.document.file
    elseif self.ui and self.ui.document and self.ui.document.file then
        return self.ui.document.file
    end

    return nil
end

-- A new matching choice affects future captures, not the identity stored in
-- an offline queue. Persist immediately so the reader and library instances
-- continue with the same choice after the book closes or KOReader restarts.
function CWNGSync:setDocumentMatching(method)
    if method ~= "binary" and method ~= "filename" then return false end
    self.settings.document_matching = method
    G_reader_settings:saveSetting(self.settings_key, self.settings)
    if G_reader_settings.flush then G_reader_settings:flush() end
    self.push_timestamp = 0
    self.pull_timestamp = 0
    return true
end

-- Resolve the identity used for progress and annotation matching. Filename
-- matching never substitutes for byte integrity when installing managed files.
function CWNGSync:getDocumentDigest(file_path)
    if self.settings and self.settings.document_matching == "filename" then
        file_path = file_path or self:getCurrentDocumentFile()
        -- Hash the exact UTF-8 basename including its extension, as KOReader's
        -- KOSync filename channel does. No case folding or sidecar fallback.
        if type(file_path) ~= "string" then return nil end
        local filename = file_path:match("([^/]+)$")
        if not filename then return nil end
        return md5(filename)
    end
    return self:getDocumentContentDigest(file_path)
end

-- Binary partial MD5 for download verification and managed-file
-- ownership, independent of the reader's document matching preference.
-- Bytes on disk win; KOReader's cached sidecar value remains a fallback (#991).
function CWNGSync:getDocumentContentDigest(file_path)
    local settings_path = file_path
    if not file_path then
        file_path = self:getCurrentDocumentFile()
    end

    local function computeFromFile()
        if not file_path then
            return nil
        end

        if util.partialMD5 then
            local ok, result = pcall(util.partialMD5, file_path)
            if ok and result and result ~= "" then
                return result
            end
        end

        local ok, result = pcall(function(path)
            local f = io.open(path, "rb")
            if not f then
                return nil
            end

            -- The handle is closed on every exit, not just the clean one. A
            -- detached SD card makes seek/read throw mid-loop, and bulk library
            -- pull runs this once per book, so a success-only close leaks one
            -- descriptor per book until the device runs out.
            local ok_hash, hashed = pcall(function()
                local step = 1024
                local sample_size = 1024
                local chunks = {}
                for i = -1, 10 do
                    local position = bit.lshift(step, 2 * i)
                    local ok_seek = f:seek("set", position)
                    if not ok_seek then
                        break
                    end

                    local sample = f:read(sample_size)
                    if not sample or #sample == 0 then
                        break
                    end
                    chunks[#chunks + 1] = sample
                end

                -- Hash whatever was sampled, including nothing. The server's
                -- calculate_koreader_partial_md5 breaks out of this same loop
                -- and returns md5("") for a zero-byte file rather than None
                -- (cps/progress_syncing/checksums/koreader.py), so returning
                -- nil here would drop us onto the stale sidecar and reproduce
                -- #991 for exactly the file the server can still resolve.
                return md5(table.concat(chunks))
            end)

            pcall(f.close, f)

            if ok_hash then
                return hashed
            end
            return nil
        end, file_path)

        if ok and result and result ~= "" then
            return result
        end

        return nil
    end

    local function readCachedDigest()
        if not settings_path then
            if self.ui and self.ui.doc_settings and self.ui.doc_settings.readSetting then
                return self.ui.doc_settings:readSetting("partial_md5_checksum")
            end
            return nil
        end

        local ok, DocSettings = pcall(require, "docsettings")
        if not (ok and DocSettings) then
            return nil
        end

        local ok_open, doc_settings = pcall(DocSettings.open, DocSettings, settings_path)
        if ok_open and doc_settings and doc_settings.readSetting then
            return doc_settings:readSetting("partial_md5_checksum")
        end

        return nil
    end

    return SyncLogic.resolveDocumentDigest(computeFromFile, readCachedDigest)
end

function CWNGSync:getLibraryBookPaths()
    local paths = {}
    local seen = {}
    local document_registry_ok, DocumentRegistry = pcall(require, "document/documentregistry")

    local function addPath(path)
        if type(path) ~= "string" or path == "" or seen[path] then
            return
        end
        if document_registry_ok and DocumentRegistry and DocumentRegistry.hasProvider then
            local ok, has_provider = pcall(DocumentRegistry.hasProvider, DocumentRegistry, path)
            if not ok or not has_provider then
                return
            end
        end
        seen[path] = true
        paths[#paths + 1] = path
    end

    local function addItemPaths(items)
        if type(items) ~= "table" then
            return
        end
        for _, item in ipairs(items) do
            if type(item) == "table" and (item.is_file == nil or item.is_file) then
                addPath(item.path or item.file)
            end
        end
    end

    if self.ui and type(self.ui.selected_files) == "table" then
        for path, selected in pairs(self.ui.selected_files) do
            if selected then
                addPath(path)
            end
        end
    end

    if #paths > 0 then
        return paths
    end

    addItemPaths(self.ui and self.ui.booklist_menu and self.ui.booklist_menu.item_table)

    local chooser = self.ui and self.ui.file_chooser
    if chooser then
        local items = chooser.item_table
        if chooser.getList and chooser.path then
            local ok, result = pcall(function()
                if chooser.getCollate then
                    return chooser:getList(chooser.path, chooser:getCollate())
                end
                return chooser:getList(chooser.path)
            end)
            if ok and type(result) == "table" then
                items = result
            end
        end
        addItemPaths(items)
    end

    return paths
end

function CWNGSync:getLibraryRootPath()
    local chooser = self.ui and self.ui.file_chooser
    if chooser and chooser.path and util.directoryExists(chooser.path) then
        return chooser.path
    end

    local home_dir = G_reader_settings:readSetting("home_dir")
    if home_dir and util.directoryExists(home_dir) then
        return home_dir
    end

    local lastdir = G_reader_settings:readSetting("lastdir")
    if lastdir and util.directoryExists(lastdir) then
        return lastdir
    end

    if Device.home_dir and util.directoryExists(Device.home_dir) then
        return Device.home_dir
    end

    return nil
end

function CWNGSync:getLibraryBooksForSync()
    local paths = self:getLibraryBookPaths()
    if #paths > 0 then
        logger.dbg("CWNGSync: [Bulk Pull] using current view paths", #paths)
        return paths, false, nil
    end

    local root_path = self:getLibraryRootPath()
    if not root_path then
        logger.dbg("CWNGSync: [Bulk Pull] no library root available for fallback scan")
        return {}, false, nil
    end

    logger.dbg("CWNGSync: [Bulk Pull] scanning fallback root", root_path)

    local document_registry_ok, DocumentRegistry = pcall(require, "document/documentregistry")
    local seen = {}
    paths = {}

    util.findFiles(root_path, function(path)
        if seen[path] then
            return
        end
        if document_registry_ok and DocumentRegistry and DocumentRegistry.hasProvider then
            local ok, has_provider = pcall(DocumentRegistry.hasProvider, DocumentRegistry, path)
            if ok and has_provider then
                seen[path] = true
                paths[#paths + 1] = path
            end
        end
    end, true)

    logger.dbg("CWNGSync: [Bulk Pull] fallback scan found", #paths, "supported books under", root_path)

    return paths, true, root_path
end

local function inventoryRelativePath(path, root_path)
    if root_path and path:sub(1, #root_path) == root_path
            and (root_path:sub(-1) == "/"
                or path:sub(#root_path + 1, #root_path + 1) == "/") then
        local relative = path:sub(#root_path + 1):gsub("^/+", "")
        if relative ~= "" then
            return relative
        end
    end
    return path:match("([^/]+)$")
end

function CWNGSync:getInventoryBooks()
    -- Inventory describes the device, so it must never inherit bulk pull's
    -- selected/current-view shortcut. Prefer KOReader's configured home (which
    -- can itself be an SD-card library), then use progressively weaker roots.
    local root_path = self:getDeliveryRootPath()
    if not root_path then
        return {}, nil
    end

    local isPlaceholder = self:libraryEnabled() and self:libraryPlaceholderTest()
    local document_registry_ok, DocumentRegistry = pcall(require, "document/documentregistry")
    local paths = {}
    local seen = {}
    -- A folder the reader chose for downloaded books can hold books of their
    -- own. Those have nothing to do with the library and are not reported.
    local only_ours = self:libraryEnabled() and root_path ~= self:getLibraryRoot()
    -- Nor are books another account left there, until a sync sets them aside.
    local left = only_ours and self:leftBooksIn(root_path)
    if left and left.owner then return {}, root_path end
    util.findFiles(root_path, function(path)
        if seen[path] then
            return
        end
        local name = path:match("[^/]+$")
        if only_ours and (not Library.isOurName(name) or (left and left.names[name])) then
            return
        end
        -- A cover waiting to be downloaded is not a book on this device.
        if isPlaceholder and isPlaceholder(path) then
            return
        end
        if document_registry_ok and DocumentRegistry and DocumentRegistry.hasProvider then
            local ok, has_provider = pcall(DocumentRegistry.hasProvider, DocumentRegistry, path)
            if ok and has_provider then
                seen[path] = true
                paths[#paths + 1] = path
            end
        end
    end, not only_ours)
    return paths, root_path
end

function CWNGSync:buildInventory(paths, root_path)
    local inventory = {}
    for _, file_path in ipairs(paths) do
        local checksum = self:getDocumentDigest(file_path)
        local ok, attributes = pcall(lfs.attributes, file_path)
        local lpath = inventoryRelativePath(file_path, root_path)
        if checksum and lpath and ok and type(attributes) == "table"
                and type(attributes.size) == "number"
                and type(attributes.modification) == "number" then
            inventory[#inventory + 1] = {
                lpath = lpath,
                checksum = checksum,
                size = math.floor(attributes.size),
                mtime = math.floor(attributes.modification),
            }
        else
            logger.warn("CWNGSync: skipping unreadable inventory entry", file_path)
        end
    end
    return inventory
end

function CWNGSync:reportInventory(interactive, ensure_networking, on_complete)
    if interactive then Reach.tryNow() end
    if not self.settings.password then
        if interactive then
            UIManager:show(InfoMessage:new{ text = _("Please login before reporting this device's library.") })
        end
        if on_complete then on_complete(false, nil, "missing credentials") end
        return
    end
    if not ensureServerConfigured(self.settings.server) then
        if on_complete then on_complete(false, nil, "missing server") end
        return
    end
    if ensure_networking and NetworkMgr:willRerunWhenOnline(function()
            self:reportInventory(interactive, ensure_networking, on_complete)
        end) then
        return
    end

    local paths, root_path = self:getInventoryBooks()
    local inventory = self:buildInventory(paths, root_path)
    local free_space, total_space = self:getStorageSpace(root_path)
    local CWNGSyncClient = require("CWNGSyncClient")
    local client = CWNGSyncClient:new{
        service_url = self.settings.server .. "/kosync",
        service_spec = self.path .. "/api.json"
    }
    client:report_inventory(
        self.settings.username,
        self.settings.password,
        Device.model,
        self.device_id,
        inventory,
        free_space,
        total_space,
        function(ok, body, reason)
            if ok and type(body) == "table" then
                logger.info("CWNGSync: device inventory reported", {
                    accepted = body.accepted,
                    matched = body.matched,
                })
                if interactive then
                    UIManager:show(InfoMessage:new{
                        text = T(_("Device library reported: %1 books, %2 matched."),
                            body.accepted or 0, body.matched or 0),
                        timeout = 4,
                    })
                end
                if on_complete then on_complete(true, body) end
            else
                logger.warn("CWNGSync: device inventory report failed", reason or "unknown error")
                if interactive then
                    UIManager:show(InfoMessage:new{
                        text = T(_("Device library report failed: %1"), reason or _("unknown error")),
                        timeout = 5,
                    })
                end
                if on_complete then on_complete(false, body, reason) end
            end
        end)
end

function CWNGSync:getDeliveryRootPath()
    local function usableRoot(candidate)
        return candidate and util.directoryExists(candidate) and candidate or nil
    end
    -- With the library on, sent books land in it: that is where the reader
    -- looks, and a sent book replaces its own cover there.
    if self:libraryEnabled() then
        if not self:booksFolderAway() and usableRoot(self:getBooksFolder()) then
            return self:getBooksFolder()
        end
        local root = self:getLibraryRoot()
        if root and not util.directoryExists(root) then util.makePath(root) end
        if usableRoot(root) then return root end
    end
    return usableRoot(G_reader_settings:readSetting("home_dir"))
        or usableRoot(Device.home_dir)
        or usableRoot(G_reader_settings:readSetting("lastdir"))
        or usableRoot(self.ui and self.ui.file_chooser and self.ui.file_chooser.path)
end

function CWNGSync:getStorageSpace(root_path)
    if type(root_path) ~= "string" or root_path == "" then return nil, nil end
    local ok, total, free, available = pcall(ffiUtil.df, root_path)
    if not ok or type(total) ~= "number" then return nil, nil end
    local usable = tonumber(available) or tonumber(free)
    if usable == nil or usable < 0 or total < usable then return nil, nil end
    return math.floor(usable), math.floor(total)
end

function CWNGSync:syncDeviceCapabilities(interactive, ensure_networking)
    if interactive then Reach.tryNow() end
    if not self.settings.username or not self.settings.password
            or not ensureServerConfigured(self.settings.server) then
        return
    end
    if ensure_networking and NetworkMgr:willRerunWhenOnline(function()
            self:syncDeviceCapabilities(interactive, ensure_networking)
        end) then
        return
    end
    local root_path = self:getDeliveryRootPath()
    if not root_path then return end
    local CWNGSyncClient = require("CWNGSyncClient")
    local client = CWNGSyncClient:new{
        service_url = self.settings.server .. "/kosync",
        service_spec = self.path .. "/api.json",
    }

    local function syncCollections()
        -- The library builds shelves from its own manifest, cloud books
        -- included; the inventory-only snapshot would duplicate them.
        if self:libraryEnabled() then
            self:retireSnapshotCollections()
            return
        end
        client:get_collections(
            self.settings.username, self.settings.password, Device.model, self.device_id,
            function(ok, snapshot, reason)
                if not ok or type(snapshot) ~= "table" then
                    logger.warn("CWNGSync: collection snapshot failed", reason or "unknown error")
                    return
                end
                local ReadCollection = require("readcollection")
                local state = G_reader_settings:readSetting("cwngsync_collection_state") or {}
                local applied, apply_reason = DeviceCollections.apply(
                    snapshot, root_path, ReadCollection, state)
                if not applied then
                    logger.warn("CWNGSync: collection apply failed", apply_reason or "unknown error")
                    return
                end
                G_reader_settings:saveSetting("cwngsync_collection_state", state)
                if G_reader_settings.flush then
                    pcall(G_reader_settings.flush, G_reader_settings)
                end
                client:complete_collections(
                    self.settings.username, self.settings.password, Device.model,
                    self.device_id, snapshot.revision,
                    function(acknowledged, _body, ack_reason)
                        if not acknowledged then
                            logger.warn("CWNGSync: collection acknowledgement failed",
                                ack_reason or "unknown error")
                        end
                    end)
            end)
    end

    -- The server hands out one named deletion per claim, so a sync drains the
    -- queue claim by claim (#2328: claiming once removed one file per sync).
    local deleted_paths = {}
    local function finishDeletions()
        if #deleted_paths > 0 then
            self:refreshLibraryViews(deleted_paths)
        end
        syncCollections()
    end

    local function drainDeletions(remaining)
        client:claim_deletion(
            self.settings.username, self.settings.password, Device.model, self.device_id,
            function(ok, body, reason)
                if not ok or type(body) ~= "table" then
                    logger.warn("CWNGSync: deletion claim failed", reason or "unknown error")
                    finishDeletions()
                    return
                end
                local deletion = body.deletion
                if type(deletion) ~= "table" then
                    finishDeletions()
                    return
                end
                local deleted, delete_reason, deleted_path = DeviceActions.deleteNamed(
                    deletion, root_path, {
                        attributes = lfs.attributes,
                        digest = function(path) return self:getDocumentContentDigest(path) end,
                        remove = util.removeFile,
                    })
                client:complete_deletion(
                    self.settings.username, self.settings.password, Device.model, self.device_id,
                    deletion.id, deletion.claim_token, deleted, delete_reason,
                    function(completed, _complete_body, complete_reason)
                        if not completed then
                            -- The row stays claimed and the next claim would
                            -- return it again; leave it for the next sync.
                            logger.warn("CWNGSync: deletion acknowledgement failed",
                                complete_reason or "unknown error")
                            finishDeletions()
                            return
                        end
                        if deleted_path then
                            table.insert(deleted_paths, deleted_path)
                        end
                        if remaining > 1 then
                            -- Not nextTick: sync requests block unless Turbo
                            -- is on, and KOReader runs a nextTick chain to the
                            -- end before it reads a single tap. A task that is
                            -- not yet due lets the reader in between deletions.
                            UIManager:scheduleIn(0.5, function() drainDeletions(remaining - 1) end)
                        else
                            finishDeletions()
                        end
                    end)
            end)
    end
    drainDeletions(50)
end

function CWNGSync:getDeliveryReceipt(delivery_id)
    local receipts = G_reader_settings:readSetting(DELIVERY_RECEIPTS_KEY) or {}
    return receipts[tostring(delivery_id)]
end

function CWNGSync:persistDeliveryReceipt(receipt)
    local receipts = G_reader_settings:readSetting(DELIVERY_RECEIPTS_KEY) or {}
    receipts[tostring(receipt.delivery_id)] = receipt
    G_reader_settings:saveSetting(DELIVERY_RECEIPTS_KEY, receipts)
    if G_reader_settings.flush then
        local ok, error_message = pcall(G_reader_settings.flush, G_reader_settings)
        if not ok then return false, tostring(error_message) end
    end
    return true
end

function CWNGSync:clearDeliveryReceipt(delivery_id)
    local receipts = G_reader_settings:readSetting(DELIVERY_RECEIPTS_KEY) or {}
    receipts[tostring(delivery_id)] = nil
    G_reader_settings:saveSetting(DELIVERY_RECEIPTS_KEY, receipts)
    if G_reader_settings.flush then
        pcall(G_reader_settings.flush, G_reader_settings)
    end
end


-- `skipped` lists the queued books this run could not install. The server leaves
-- them out of later offers, so one bad book doesn't hold back the rest.
function CWNGSync:collectDeliveries(
        interactive, ensure_networking, remaining, collected, inventory_ready,
        collection_token, skipped)
    local collection_owned
    if collection_token ~= nil then
        -- Only a continuation holding the live run's opaque token may recurse.
        -- A delayed callback from an already-finished run is stale and must not
        -- silently resurrect collection after ownership has been released.
        collection_owned = self.delivery_collection_running == collection_token
        if not collection_owned then return end
    elseif self.delivery_collection_running ~= nil then
        -- ReaderReady, NetworkConnected and the manual menu all enter without
        -- a token.  While a run is in flight, those are overlapping external
        -- triggers rather than continuations of the owner.
        logger.dbg("CWNGSync: delivery collection already running")
        return
    else
        collection_token = {}
        self.delivery_collection_running = collection_token
        collection_owned = true
    end

    local function releaseCollection()
        if collection_owned and self.delivery_collection_running == collection_token then
            self.delivery_collection_running = nil
        end
    end

    -- Each download holds the screen for a moment, so stay short while a book is
    -- open. Otherwise go on until the queue is empty.
    remaining = remaining or (self.ui and self.ui.document and 20 or 5000)
    collected = collected or 0
    skipped = skipped or {}
    if not self.settings.username or not self.settings.password then
        if interactive then promptLogin() end
        releaseCollection()
        return
    end
    if not ensureServerConfigured(self.settings.server) then
        releaseCollection()
        return
    end
    if ensure_networking and NetworkMgr:willRerunWhenOnline(function()
            self:collectDeliveries(
                interactive, ensure_networking, remaining, collected,
                inventory_ready, collection_token, skipped)
        end) then
        return
    end

    -- A fresh positive observation is the authority for "already here". Wait
    -- for it to reach the server before claiming; launching both async calls
    -- together creates exactly the duplicate-delivery race inventory prevents.
    if not inventory_ready then
        self:reportInventory(interactive, false, function(inventory_ok)
            if not inventory_ok then
                releaseCollection()
                return
            end
            self:collectDeliveries(
                interactive, false, remaining, collected, true, collection_token, skipped)
        end)
        return
    end

    local root_path = self:getDeliveryRootPath()
    if not root_path then
        if interactive then
            UIManager:show(InfoMessage:new{
                text = _("Choose a device library folder before collecting queued books."),
                timeout = 5,
            })
        end
        releaseCollection()
        return
    end

    local CWNGSyncClient = require("CWNGSyncClient")
    local client = CWNGSyncClient:new{
        service_url = self.settings.server .. "/kosync",
        service_spec = self.path .. "/api.json",
    }
    local free_space, total_space = self:getStorageSpace(root_path)
    if free_space == nil or total_space == nil then
        logger.warn("CWNGSync: could not measure available delivery storage")
        releaseCollection()
        return
    end
    client:claim_delivery(
        self.settings.username,
        self.settings.password,
        Device.model,
        self.device_id,
        free_space,
        total_space,
        function(ok, body, reason)
            if not ok or type(body) ~= "table" then
                logger.warn("CWNGSync: delivery claim failed", reason or "unknown error")
                if interactive then
                    UIManager:show(InfoMessage:new{
                        text = T(_("Queued-book check failed: %1"), reason or _("unknown error")),
                        timeout = 5,
                    })
                end
                releaseCollection()
                return
            end

            -- Not nextTick: as with deletions, each claim and download blocks,
            -- and a chain of tasks due at once holds the screen until the last
            -- book (#2329).
            local function continueWith(now_collected)
                UIManager:scheduleIn(0.5, function()
                    self:collectDeliveries(
                        interactive, false, remaining - 1, now_collected,
                        true, collection_token, skipped)
                end)
            end

            local delivery = body.delivery
            if type(delivery) ~= "table" then
                if collected > 0 then
                    self:reportInventory(false, false)
                end
                if interactive and (collected > 0 or #skipped == 0) then
                    UIManager:show(InfoMessage:new{
                        text = collected > 0
                            and T(_("Collected %1 queued books."), collected)
                            or _("No books are queued for this device."),
                        timeout = 4,
                    })
                end
                releaseCollection()
                return
            end

            local installed, install_error, refusal_space = Delivery.install(delivery, root_path, {
                receipt = self:getDeliveryReceipt(delivery.id),
                attributes = lfs.attributes,
                digest = function(path) return self:getDocumentContentDigest(path) end,
                sanitize = function(name, path)
                    return util.getSafeFilename(name, path, 230, 0)
                end,
                remove = util.removeFile,
                rename = os.rename,
                persist_receipt = function(receipt)
                    return self:persistDeliveryReceipt(receipt)
                end,
                available_space = function()
                    local current_free = self:getStorageSpace(root_path)
                    return current_free or 0
                end,
                download = function(temp_path)
                    return client:download_delivery(
                        self.settings.username,
                        self.settings.password,
                        Device.model,
                        self.device_id,
                        delivery,
                        temp_path)
                end,
            })
            if not installed then
                logger.warn("CWNGSync: queued book was not installed", install_error)
                if interactive then
                    UIManager:show(InfoMessage:new{
                        text = T(_("Queued book could not be installed: %1"),
                            install_error or _("unknown error")),
                        timeout = 6,
                    })
                end
                table.insert(skipped, delivery.id)
                local function tryNext()
                    -- This many failures is a problem with the device or the
                    -- connection, not with one book.
                    if remaining > 1 and #skipped < 10 then
                        continueWith(collected)
                    else
                        releaseCollection()
                    end
                end
                if install_error ~= "insufficient storage" then
                    tryNext()
                    return
                end
                local current_free, current_total = self:getStorageSpace(root_path)
                current_free = current_free or tonumber(refusal_space) or 0
                current_total = current_total or math.max(total_space, current_free)
                client:refuse_delivery(
                    self.settings.username, self.settings.password, Device.model,
                    self.device_id, delivery.id, delivery.claim_token,
                    "insufficient_storage", current_free, current_total,
                    function(refused, _refusal_body, refusal_reason)
                        if not refused then
                            logger.warn("CWNGSync: delivery refusal report failed",
                                refusal_reason or "unknown error")
                        end
                        tryNext()
                    end)
                return
            end

            local noted, note_error = pcall(self.noteDelivered, self, installed, delivery.book_id)
            if not noted then logger.warn("CWNGSync: could not note the sent book", note_error) end
            self:startCopyAtSavedPlace(installed.path)
            self:refreshLibraryViews({ installed.path })
            Home.bookArrived(installed.path)
            client:complete_delivery(
                self.settings.username,
                self.settings.password,
                Device.model,
                self.device_id,
                delivery.id,
                delivery.claim_token,
                installed.lpath,
                installed.checksum,
                installed.size,
                installed.mtime,
                function(completed, _complete_body, complete_reason)
                    if not completed then
                        logger.warn("CWNGSync: queued book completion failed",
                            complete_reason or "unknown error")
                        if interactive then
                            UIManager:show(InfoMessage:new{
                                text = T(_("Book installed, but confirmation failed: %1"),
                                    complete_reason or _("unknown error")),
                                timeout = 6,
                            })
                        end
                        releaseCollection()
                        return
                    end
                    self:clearDeliveryReceipt(delivery.id)
                    logger.info("CWNGSync: queued book installed", installed.lpath)
                    if remaining > 1 then
                        -- A whole library takes minutes.
                        if interactive and (collected + 1) % 10 == 0 then
                            UIManager:show(InfoMessage:new{
                                text = T(_("Collected %1 queued books so far."), collected + 1),
                                timeout = 2,
                            })
                        end
                        continueWith(collected + 1)
                    else
                        if interactive then
                            UIManager:show(InfoMessage:new{
                                text = T(_("Collected %1 queued books."), collected + 1),
                                timeout = 4,
                            })
                        end
                        releaseCollection()
                    end
                end)
        end,
        skipped)
end

function CWNGSync:refreshLibraryViews(changed_files)
    if type(changed_files) ~= "table" or #changed_files == 0 then
        return
    end

    logger.dbg("CWNGSync: [Refresh] invalidating metadata for", #changed_files, "books")
    for _, file_path in ipairs(changed_files) do
        BookList.resetBookInfoCache(file_path)

        if self.ui and self.ui.file_chooser and self.ui.file_chooser.resetBookInfoCache then
            self.ui.file_chooser.resetBookInfoCache(file_path)
        end
        if self.ui and self.ui.booklist_menu and self.ui.booklist_menu.resetBookInfoCache then
            self.ui.booklist_menu.resetBookInfoCache(file_path)
        end

        UIManager:broadcastEvent(Event:new("InvalidateMetadataCache", file_path))
    end
    UIManager:broadcastEvent(Event:new("BookMetadataChanged"))

    local refreshed = {}
    local function refreshMenu(menu, name)
        if type(menu) ~= "table" or type(menu.updateItems) ~= "function" or refreshed[menu] then
            return
        end
        refreshed[menu] = true
        logger.dbg("CWNGSync: [Refresh] refreshing", name)
        menu.no_refresh_covers = nil
        menu:updateItems(1, true)
    end

    Home.refreshShown()
    refreshMenu(self.ui and self.ui.file_chooser, "file chooser")
    refreshMenu(self.ui and self.ui.booklist_menu, "book list menu")
    refreshMenu(self.ui and self.ui.menu, "menu")

    -- The file browser on screen now. A sync that started in one can end after a
    -- book was opened from it: then it is closed and there is none (KOReader's
    -- getMenuInstance() fails, which ended the sync halfway).
    local FileManager = require("apps/filemanager/filemanager")
    refreshMenu(FileManager.instance and FileManager.instance.file_chooser, "file browser")
end

-- Whether a book that is not open was read in this copy. A cloud book's cover
-- has the percentage from the website, but no place to open at. Bulk pull
-- restores a same-device position only onto a book that wasn't (#2380).
function CWNGSync:wasReadHere(file_path)
    local DocSettings = require("docsettings")
    local doc_settings = DocSettings:open(file_path)
    return doc_settings:readSetting("last_xpointer") ~= nil
        or (tonumber(doc_settings:readSetting("last_page")) or 0) > 1
end

function CWNGSync:applyProgressToBook(file_path, progress, percentage)
    local DocSettings = require("docsettings")
    local doc_settings = DocSettings:open(file_path)
    local summary = doc_settings:readSetting("summary") or {}
    local previous_percent = doc_settings:readSetting("percent_finished")
    local previous_page = doc_settings:readSetting("last_page")
    local previous_xpointer = doc_settings:readSetting("last_xpointer")
    local previous_status = summary.status
    -- Only a non-empty string is a locator. Guarding here rather than trusting
    -- callers because the failure is silent and permanent: `saveSetting` writes
    -- whatever it is given, and in Lua `"" ~= nil`, so an empty progress from
    -- any future caller would pass a nil-check upstream and then be stored as
    -- the document's last_xpointer -- an unresolvable position the reader
    -- cannot recover from on its own.
    if type(progress) ~= "string" or progress == "" then
        if tonumber(progress) == nil then
            logger.dbg("CWNGSync: [Apply] refusing unusable progress for", file_path, progress)
            return false
        end
    end
    -- The percentage-only sentinel is a non-empty string, so it clears the
    -- check above and would be saved verbatim as last_xpointer. It names a
    -- percentage held in another field, never a position this engine can
    -- resolve, and this function writes the sidecar for a book that is not
    -- open -- so there is nothing to convert it against even in principle.
    if progress == SyncLogic.PERCENTAGE_ONLY_LOCATOR then
        logger.dbg("CWNGSync: [Apply] refusing percentage-only sentinel for", file_path)
        return false
    end

    local new_page = tonumber(progress)
    local new_xpointer = new_page == nil and progress or nil

    logger.dbg("CWNGSync: [Apply] start for", file_path)
    logger.dbg("CWNGSync: [Apply] previous settings", {
        percent_finished = previous_percent,
        last_page = previous_page,
        last_xpointer = previous_xpointer,
        status = previous_status,
    })

    doc_settings:saveSetting("percent_finished", percentage)
    if new_page ~= nil then
        doc_settings:saveSetting("last_page", new_page)
        if doc_settings.delSetting then
            doc_settings:delSetting("last_xpointer")
        end
    else
        doc_settings:saveSetting("last_xpointer", progress)
        if doc_settings.delSetting then
            doc_settings:delSetting("last_page")
        end
    end

    if percentage >= 1 then
        summary.status = "complete"
    elseif summary.status == "complete" then
        summary.status = "reading"
    end
    doc_settings:saveSetting("summary", summary)

    logger.dbg("CWNGSync: [Apply] new settings", {
        percent_finished = percentage,
        last_page = new_page,
        last_xpointer = new_xpointer,
        status = summary.status,
    })

    doc_settings:flush()

    local changed = SyncLogic.didBookProgressChange({
        percent_finished = previous_percent,
        last_page = previous_page,
        last_xpointer = previous_xpointer,
        status = previous_status,
    }, {
        percent_finished = percentage,
        last_page = new_page,
        last_xpointer = new_xpointer,
        status = summary.status,
    })
    logger.dbg("CWNGSync: [Apply] result for", file_path, changed and "changed" or "unchanged")
    logger.dbg("CWNGSync: [Apply] finished for", file_path)
    return changed
end

function CWNGSync:pullLibraryProgress(ensure_networking)
    Reach.tryNow()
    if not self.settings.username or not self.settings.password then
        promptLogin()
        return
    end

    if not ensureServerConfigured(self.settings.server) then
        return
    end

    local now = UIManager:getElapsedTimeSinceBoot()
    if ensure_networking and NetworkMgr:willRerunWhenOnline(function() self:pullLibraryProgress(ensure_networking) end) then
        return
    end

    logger.dbg("CWNGSync: [Bulk Pull] start")

    local paths, used_root_scan, root_path = self:getLibraryBooksForSync()
    if #paths == 0 then
        logger.dbg("CWNGSync: [Bulk Pull] end with no books found")
        UIManager:show(InfoMessage:new{
            text = used_root_scan and T(_("No supported books were found under %1."), root_path)
                or _("No books were found in the current library view."),
            timeout = 3,
        })
        return
    end

    local CWNGSyncClient = require("CWNGSyncClient")
    local client = CWNGSyncClient:new{
        service_url = self.settings.server .. "/kosync",
        service_spec = self.path .. "/api.json"
    }

    local index = 1
    local remote_found = 0
    local changed = 0
    local missing = 0
    local failed = 0
    local changed_files = {}

    local function finish()
        self.pull_timestamp = now
        self:refreshLibraryViews(changed_files)
        logger.dbg("CWNGSync: [Bulk Pull] end", {
            remote_found = remote_found,
            changed = changed,
            missing = missing,
            failed = failed,
            used_root_scan = used_root_scan,
            root_path = root_path,
        })
        UIManager:show(InfoMessage:new{
            text = T(_("Library sync finished. Remote progress: %1, changed: %2, no remote progress: %3, failed: %4."), remote_found, changed, missing, failed),
            timeout = 5,
        })
    end

    local function pullNextBook()
        local file_path = paths[index]
        index = index + 1

        if not file_path then
            finish()
            return
        end

        logger.dbg("CWNGSync: [Bulk Pull] syncing path", file_path)

        local doc_digest = self:getDocumentDigest(file_path)
        if not doc_digest then
            logger.warn("CWNGSync: Unable to compute document digest for", file_path)
            failed = failed + 1
            pullNextBook()
            return
        end

        local ok, err = pcall(client.get_progress,
            client,
            self.settings.username,
            self.settings.password,
            doc_digest,
            Device.model,
            self.device_id,
            function(request_ok, body)
                logger.dbg("CWNGSync: [Bulk Pull] server response for", file_path, "ok=", request_ok, "body=", body)
                if not request_ok or type(body) ~= "table" then
                    failed = failed + 1
                    pullNextBook()
                    return
                end

                local remote = SyncLogic.resolveRemotePosition(body)

                if remote.kind ~= "locator" then
                    -- Includes percentage-only positions (#1366). Bulk pull
                    -- writes the sidecar for a book that is NOT open, and a
                    -- percentage cannot be turned into a locator without the
                    -- document being rendered -- that conversion is the engine's
                    -- and only exists once the book is loaded. Storing the
                    -- percentage alone would be worse than skipping: KOReader
                    -- resumes from the locator, so the sidecar would claim a
                    -- position the reader does not open at, and the next page
                    -- turn would overwrite the claim anyway.
                    --
                    -- These positions are applied on the single-document path
                    -- instead, where the book IS open and GotoPercent works --
                    -- which is the flow the report describes: open the book on
                    -- KOReader and land where the browser got to.
                    missing = missing + 1
                    pullNextBook()
                    return
                end

                -- The sidecar is only read for this device's own pushes.
                if SyncLogic.isRemoteProgressFromThisDevice(body, Device.model, self.device_id)
                        and SyncLogic.shouldIgnoreOwnRemoteProgress(body, Device.model, self.device_id, false,
                            self:wasReadHere(file_path)) then
                    logger.dbg("CWNGSync: [Bulk Pull] skipping same-device progress for", file_path)
                    pullNextBook()
                    return
                end

                local percentage = Math.roundPercent(tonumber(body.percentage) or 0)
                remote_found = remote_found + 1
                local apply_ok, changed_or_err = pcall(self.applyProgressToBook, self, file_path, body.progress, percentage)
                if apply_ok then
                    if changed_or_err then
                        changed = changed + 1
                        changed_files[#changed_files + 1] = file_path
                    end
                    logger.dbg("CWNGSync: [Bulk Pull] applied remote progress for", file_path)
                else
                    logger.dbg("CWNGSync: failed applying pulled progress for", file_path, changed_or_err)
                    failed = failed + 1
                end
                pullNextBook()
            end, nil, SyncLogic.progressContentDigest(self, doc_digest, file_path),
            CWNGSyncClient.INTERACTIVE_PROGRESS_TIMEOUTS)
        if not ok then
            logger.dbg("CWNGSync: failed pulling library progress for", file_path, err)
            failed = failed + 1
            pullNextBook()
        end
    end

    pullNextBook()
end

-- `position` is a descriptor from SyncLogic.resolveRemotePosition, not a raw
-- progress string.
--
-- A percentage-only position (#1366) is seeked with GotoPercent, which both
-- engines implement (ReaderRolling:onGotoPercent, ReaderPaging:onGotoPercent)
-- and which takes whole percent. It lands near where the other device stopped
-- rather than exactly there -- the sending side had no locator this engine
-- could resolve, so approximate is the best available answer and is still much
-- closer than not moving at all.
function CWNGSync:syncToProgress(position)
    if type(position) ~= "table" or position.kind == "none" then
        logger.dbg("CWNGSync: [Sync] no usable remote position")
        return
    end

    if position.kind == "percentage" then
        logger.dbg("CWNGSync: [Sync] progress to", position.percent_whole, "%")
        self.ui:handleEvent(Event:new("GotoPercent", position.percent_whole))
        self:recordOpenedPosition()
        return
    end

    logger.dbg("CWNGSync: [Sync] progress to", position.progress)
    if self.ui.document.info.has_pages then
        self.ui:handleEvent(Event:new("GotoPage", tonumber(position.progress)))
    else
        self.ui:handleEvent(Event:new("GotoXPointer", position.progress))
    end
    self:recordOpenedPosition()
end

function CWNGSync:updateProgress(ensure_networking, interactive, on_suspend)
    if interactive then Reach.tryNow() end
    if not self.settings.username or not self.settings.password then
        if interactive then
            promptLogin()
        end
        return
    end

    if not self:hasCurrentDocument() then
        if interactive then
            showNoBookMessage()
        end
        return
    end

    if not ensureServerConfigured(self.settings.server) then
        return
    end

    local now = UIManager:getElapsedTimeSinceBoot()
    if not interactive and now - self.push_timestamp <= API_CALL_DEBOUNCE_DELAY then
        logger.dbg("CWNGSync: We've already pushed progress less than 25s ago!")
        return
    end

    if ensure_networking and NetworkMgr:willRerunWhenOnline(function() self:updateProgress(ensure_networking, interactive, on_suspend) end) then
        return
    end

    local CWNGSyncClient = require("CWNGSyncClient")
    local client = CWNGSyncClient:new{
        service_url = self.settings.server .. "/kosync",
        service_spec = self.path .. "/api.json"
    }
    local current_file = self:getCurrentDocumentFile()
    logger.dbg("CWNGSync: [Push] start for", current_file)
    local doc_digest = self:getDocumentDigest()
    if not doc_digest then
        logger.warn("CWNGSync: Unable to compute document digest for", current_file)
        if interactive then
            UIManager:show(InfoMessage:new{
                text = _("Unable to compute document checksum for this book."),
                timeout = 3,
            })
        end
        return
    end
    local progress = self:getLastProgress()
    local percentage = self:getLastPercent()
    logger.dbg("CWNGSync: [Push] payload", {
        file = current_file,
        document = doc_digest,
        progress = progress,
        percentage = percentage,
        device = Device.model,
        device_id = self.device_id,
    })
    local content_digest = SyncLogic.progressContentDigest(self, doc_digest)
    local manual = interactive and not on_suspend
    local timeouts = manual and CWNGSyncClient.INTERACTIVE_PROGRESS_TIMEOUTS or nil
    local function reportPushOutcome(pushed)
        if not interactive then return end
        if pushed then
            UIManager:show(InfoMessage:new{
                text = _("Progress has been pushed."),
                timeout = 3,
            })
        else
            showSyncError()
        end
    end
    local ok, err = pcall(client.update_progress,
        client,
        self.settings.username,
        self.settings.password,
        doc_digest,
        progress,
        percentage,
        Device.model,
        self.device_id,
        function(push_ok, body, reason)
            logger.dbg("CWNGSync: [Push] progress to", percentage * 100, "% =>", progress, "for", current_file)
            logger.dbg("CWNGSync: ok:", push_ok, "body:", body)
            if push_ok or not manual or not SyncLogic.isTimeoutReason(reason) then
                reportPushOutcome(push_ok)
                return
            end
            Reach.tryNow()
            local verified, verify_err = pcall(client.get_progress,
                client,
                self.settings.username,
                self.settings.password,
                doc_digest,
                Device.model,
                self.device_id,
                function(pull_ok, pull_body)
                    if pull_ok and type(pull_body) == "string" and pull_body:find("^(%s*){") ~= nil
                            and Json and Json.decode then
                        local decoded_ok, decoded = pcall(Json.decode, pull_body)
                        if decoded_ok then pull_body = decoded end
                    end
                    reportPushOutcome(pull_ok and SyncLogic.serverHasPushedProgress(
                        pull_body, progress, percentage, self.device_id))
                end, nil, content_digest, timeouts)
            if not verified then
                logger.dbg("CWNGSync: [Push] timeout check failed for", current_file, verify_err)
                reportPushOutcome(false)
            end
        end, nil, nil, content_digest, timeouts)
    if not ok then
        if interactive then showSyncError() end
        if err then logger.dbg("err:", err) end
        logger.dbg("CWNGSync: [Push] request setup failed for", current_file, err)
    else
        -- This is solely for onSuspend's sake, to clear the ghosting left by the "Connected" InfoMessage
        if on_suspend then
            -- Our top-level widget should be the "Connected to network" InfoMessage from NetworkMgr's reconnectOrShowNetworkMenu
            local widget = UIManager:getTopmostVisibleWidget()
            if widget and widget.modal and widget.tag == "NetworkMgr" and not widget.dismiss_callback then
                -- We want a full-screen flash on dismiss
                widget.dismiss_callback = function()
                    -- Enqueued, because we run before the InfoMessage's close
                    UIManager:setDirty(nil, "full")
                end
            end
        end
    end

    if on_suspend then
        -- NOTE: We want to murder Wi-Fi once we're done in this specific case (i.e., Suspend),
        --       because some of our hasWifiManager targets will horribly implode when attempting to suspend with the Wi-Fi chip powered on,
        --       and they'll have attempted to kill Wi-Fi well before *we* run (e.g., in `Device:onPowerEvent`, *before* actually sending the Suspend Event)...
        if Device:hasWifiManager() then
            NetworkMgr:disableWifi()
        end
    end

    self.push_timestamp = now
end

-- `patient`: the reader asked for a sync that shows no message for this part.
function CWNGSync:getProgress(ensure_networking, interactive, patient)
    if interactive then Reach.tryNow() end
    if not self.settings.username or not self.settings.password then
        if interactive then
            promptLogin()
        end
        return
    end

    if not self:hasCurrentDocument() then
        if interactive then
            local root_path = self:getLibraryRootPath()
            UIManager:show(ConfirmBox:new{
                text = root_path
                    and T(_("No book is currently open. Pull progress for all books under %1?"), root_path)
                    or _("No book is currently open. Pull progress for all books in the current library view?"),
                ok_callback = function()
                    self:pullLibraryProgress(ensure_networking)
                end,
            })
        end
        return
    end

    if not ensureServerConfigured(self.settings.server) then
        return
    end

    local now = UIManager:getElapsedTimeSinceBoot()
    if not interactive and now - self.pull_timestamp <= API_CALL_DEBOUNCE_DELAY then
        logger.dbg("CWNGSync: We've already pulled progress less than 25s ago!")
        return
    end

    if ensure_networking and NetworkMgr:willRerunWhenOnline(function() self:getProgress(ensure_networking, interactive) end) then
        return
    end

    local CWNGSyncClient = require("CWNGSyncClient")
    local client = CWNGSyncClient:new{
        service_url = self.settings.server .. "/kosync",
        service_spec = self.path .. "/api.json"
    }
    local current_file = self:getCurrentDocumentFile()
    logger.dbg("CWNGSync: [Pull] start for", current_file)
    local doc_digest = self:getDocumentDigest()
    if not doc_digest then
        logger.warn("CWNGSync: Unable to compute document digest for", current_file)
        if interactive then
            UIManager:show(InfoMessage:new{
                text = _("Unable to compute document checksum for this book."),
                timeout = 3,
            })
        end
        return
    end
    local timeouts = (interactive or patient)
        and CWNGSyncClient.INTERACTIVE_PROGRESS_TIMEOUTS or nil
    -- Set before asking: a request that fails clears it, so the next try is
    -- not mistaken for a repeat.
    self.pull_timestamp = now
    local ok, err = pcall(client.get_progress,
        client,
        self.settings.username,
        self.settings.password,
        doc_digest,
        Device.model,
        self.device_id,
        function(ok, body)
            local read_on = false
            if ok and body then
                read_on = self:placeAnswered()
            else
                self.pull_timestamp = 0
            end
            logger.dbg("CWNGSync: [Pull] progress for", current_file)
            logger.dbg("CWNGSync: ok:", ok, "body:", body)

            if not ok or not body then
                logger.dbg("CWNGSync: [Pull] end for", current_file, "with failure")
                if interactive then
                    showSyncError()
                end
                return
            end

            -- Some older KOReader Spore versions can return the raw JSON string
            -- rather than a Lua table as the body.
            if type(body) == "string" and body:find("^(%s*){") ~= nil then
                logger.dbg("CWNGSync: attempting to decode body payload as json string")
                local decoded_ok, decoded_body = pcall(function()
                    return Json.decode(body)
                end)
                body = decoded_body
                if interactive and not decoded_ok then
                    showSyncError()
                    return
                end
            end

            if type(body) ~= "table" then
                logger.dbg("CWNGSync: [Pull] end for", current_file, "with invalid body")
                if interactive then
                    showSyncError()
                end
                return
            end

            local remote = SyncLogic.resolveRemotePosition(body)

            if not body.percentage then
                logger.dbg("CWNGSync: [Pull] end for", current_file, "with no remote progress")
                if interactive then
                    UIManager:show(InfoMessage:new{
                        text = _("No progress found for this document."),
                        timeout = 3,
                    })
                end
                return
            end

            if remote.kind == "none" then
                logger.dbg("CWNGSync: [Pull] end for", current_file, "with unusable progress field")
                if interactive then
                    showSyncError()
                end
                return
            end

            local progress = self:getLastProgress()
            local percentage = self:getLastPercent()
            local has_own_place = self:openBookHasOwnPlace()
            if SyncLogic.shouldIgnoreOwnRemoteProgress(body, Device.model, self.device_id, interactive, has_own_place) then
                logger.dbg("CWNGSync: [Pull] end for", current_file, "latest progress already belongs to this device")
                return
            end

            body.percentage = Math.roundPercent(tonumber(body.percentage) or 0)
            logger.dbg("CWNGSync: Current progress:", percentage * 100, "% =>", progress)

            if percentage == body.percentage
            or body.progress == progress
            or (not interactive and self:startedAt(current_file, body.progress)) then
                logger.dbg("CWNGSync: [Pull] end for", current_file, "progress already synchronized")
                if interactive then
                    UIManager:show(InfoMessage:new{
                        text = _("The progress has already been synchronized."),
                        timeout = 3,
                    })
                end
                return
            end

            -- The progress needs to be updated.
            if interactive then
                -- This device's own push, while the book has a position of its
                -- own: usually the reader has moved on since, so ask rather
                -- than jump back (#2380). With no local position it applies
                -- straight away, like any other device's.
                if has_own_place and SyncLogic.isRemoteProgressFromThisDevice(body, Device.model, self.device_id) then
                    UIManager:show(ConfirmBox:new{
                        text = T(_("The latest position on the server, %1%, was saved from this device. Go to it?"),
                                 Math.round(body.percentage * 100)),
                        ok_callback = function()
                            self:syncToProgress(remote)
                            showSyncedMessage()
                        end,
                    })
                    return
                end
                -- If user actively pulls progress from other devices,
                -- we always update the progress without further confirmation.
                self:syncToProgress(remote)
                showSyncedMessage()
                logger.dbg("CWNGSync: [Pull] end for", current_file, "interactive sync applied", {
                    remote_progress = body.progress,
                    remote_percentage = body.percentage,
                })
                return
            end

            local self_older
            -- Reading percentage defines direction. Device clocks and local
            -- resume/page-turn timestamps are not comparable enough to turn
            -- a further remote position into a backwards-sync decision.
            -- Timestamp only resolves the equal-percentage case.
            if body.percentage > percentage then
                self_older = true
            elseif body.percentage < percentage then
                self_older = false
            elseif body.timestamp ~= nil then
                self_older = (body.timestamp > self.last_page_turn_timestamp)
            else
                self_older = false
            end
            if self_older then
                if self.settings.sync_forward == SYNC_STRATEGY.SILENT and not read_on then
                    self:syncToProgress(remote)
                    showSyncedMessage()
                    logger.dbg("CWNGSync: [Pull] end for", current_file, "auto-applied newer remote progress")
                elseif self.settings.sync_forward ~= SYNC_STRATEGY.DISABLE then
                    logger.dbg("CWNGSync: [Pull] awaiting prompt to apply newer remote progress for", current_file)
                    UIManager:show(ConfirmBox:new{
                        text = T(_("Sync to latest location %1% from device '%2'?"),
                                 Math.round(body.percentage * 100),
                                 body.device),
                        ok_callback = function()
                            self:syncToProgress(remote)
                        end,
                    })
                end
            else -- if not self_older then
                if self.settings.sync_backward == SYNC_STRATEGY.SILENT then
                    self:syncToProgress(remote)
                    showSyncedMessage()
                    logger.dbg("CWNGSync: [Pull] end for", current_file, "auto-applied older remote progress")
                elseif self.settings.sync_backward == SYNC_STRATEGY.PROMPT then
                    logger.dbg("CWNGSync: [Pull] awaiting prompt to apply older remote progress for", current_file)
                    UIManager:show(ConfirmBox:new{
                        text = T(_("Sync to previous location %1% from device '%2'?"),
                                 Math.round(body.percentage * 100),
                                 body.device),
                        ok_callback = function()
                            self:syncToProgress(remote)
                        end,
                    })
                end
            end
        end, nil, SyncLogic.progressContentDigest(self, doc_digest), timeouts)
    if not ok then
        if interactive then showSyncError() end
        if err then logger.dbg("err:", err) end
        logger.dbg("CWNGSync: [Pull] request setup failed for", current_file, err)
        self.pull_timestamp = 0
    end
end

function CWNGSync:_onCloseDocument()
    logger.dbg("CWNGSync: onCloseDocument")
    -- The book is still open while this event runs: capture everything now.
    -- Delivery happens now if online, else on the next connection.
    self:sendOpenBookOnClose()
end

function CWNGSync:schedulePeriodicPush()
    UIManager:unschedule(self.periodic_push_task)
    -- Use a sizable delay to make debouncing this on skim feasible...
    UIManager:scheduleIn(10, self.periodic_push_task)
    self.periodic_push_scheduled = true
end

function CWNGSync:_onPageUpdate(page)
    if page == nil then
        return
    end

    self:observeMove()
    if self.last_page ~= page then
        self.last_page = page
        self.last_page_turn_timestamp = os.time()
        if not self.settings.auto_sync then return end
        self.page_update_counter = self.page_update_counter + 1
        -- If we've already scheduled a push, regardless of the counter's state, delay it until we're *actually* idle
        if self.periodic_push_scheduled or self.settings.pages_before_update and self.page_update_counter >= self.settings.pages_before_update then
            self:schedulePeriodicPush()
        end
    end
end

-- Scroll mode moves without turning a page.
function CWNGSync:_onPosUpdate()
    self:observeMove()
end

function CWNGSync:_onResume()
    logger.dbg("CWNGSync: onResume")
    -- The device rejoins Wi-Fi by itself after waking; catch it when it does.
    self:onlineSoon()
    self:askForPlace()
end

function CWNGSync:_onSuspend()
    logger.dbg("CWNGSync: onSuspend")
    self:pauseAutomaticSync()
    if self.settings.auto_sync then self:sendOpenBookBeforeOffline() end
end

function CWNGSync:_onNetworkConnected()
    logger.dbg("CWNGSync: onNetworkConnected")
    Reach.tryNow()
    if self.online_event_task then UIManager:unschedule(self.online_event_task) end
    self.online_event_task = function()
        self.online_event_task = nil
        if self:bundlePending() then
            self:importSetupBundle()
            return
        end
        self:onDeviceOnline()
    end
    UIManager:scheduleIn(0.5, self.online_event_task)
end

function CWNGSync:_onNetworkDisconnecting()
    logger.dbg("CWNGSync: onNetworkDisconnecting")
    self:pauseAutomaticSync()
    if self.settings.auto_sync then self:sendOpenBookBeforeOffline() end
end

-- A push the reader asked for goes through the same queue as automatic ones,
-- so an older queued position can never follow it to the server.
function CWNGSync:pushNow()
    Reach.tryNow()
    if not self.settings.username or not self.settings.password then
        promptLogin()
        return
    end
    if not self:hasCurrentDocument() then
        showNoBookMessage()
        return
    end
    NetworkMgr:runWhenConnected(function()
        self:queueOpenBook(false, function(ok, reason)
            if ok then
                UIManager:show(InfoMessage:new{
                    text = reason == "newer position"
                        and _("Your place was not pushed: another device has just sent a newer one.")
                        or _("Progress has been pushed."),
                    timeout = 3,
                })
            else
                showSyncError()
            end
        end, true, true)
    end)
end

function CWNGSync:onCWNGSyncPushProgress()
    self:pushNow()
end

function CWNGSync:onCWNGSyncPullProgress()
    self:getProgress(true, true)
end

function CWNGSync:registerEvents()
    local configured = self:isConfigured()
    local auto = configured and self.settings.auto_sync
    local online = configured and (auto or self:libraryEnabled())
    self.onCloseDocument = auto and self._onCloseDocument or nil
    self.onPageUpdate = configured and self._onPageUpdate or nil
    self.onPosUpdate = configured and self._onPosUpdate or nil
    self.onSuspend = online and self._onSuspend or nil
    self.onNetworkDisconnecting = online and self._onNetworkDisconnecting or nil
    self.onResume = online and self._onResume or nil
    -- Also finishes a ready-made setup that was waiting for Wi-Fi.
    self.onNetworkConnected = self._onNetworkConnected
end

-- Phase 2: two-way highlight sync. Pull the book's annotations from the
-- server, diff against what's on the device, write server-side highlights into
-- the open book (KOReader's own annotations; KoboReader.sqlite too for a Kobo
-- kepub, so stock Nickel shows them), and push device-side highlights up.
-- Opt-in (sync_annotations).
-- The annotation_ids this device last pushed for the open document, kept in the
-- book's own sidecar so it travels with the book and is scoped to it.
--
-- This is the fact only the device has: KOReader deletes a highlight outright,
-- so without remembering what we had, "the user deleted it" and "we never had
-- it" are indistinguishable — and the server guessing between them is what
-- destroyed a second device's highlights (#920).
--
-- Losing it (fresh install, wiped sidecar) is safe by construction: an empty
-- watermark yields no deletions, so highlights survive.
local ANNOTATION_WATERMARK_KEY = "cwasync_pushed_annotation_ids"

function CWNGSync:readAnnotationWatermark()
    local doc_settings = self.ui and self.ui.doc_settings
    if not (doc_settings and doc_settings.readSetting) then return {} end
    local Foreign = require("cwng_foreign_annotations")
    return Foreign.filterIds(doc_settings:readSetting(ANNOTATION_WATERMARK_KEY), Foreign.proofs(doc_settings, self))
end

function CWNGSync:saveAnnotationWatermark(localList)
    local doc_settings = self.ui and self.ui.doc_settings
    if not (doc_settings and doc_settings.saveSetting) then return end
    local Foreign = require("cwng_foreign_annotations")
    doc_settings:saveSetting(ANNOTATION_WATERMARK_KEY,
        Foreign.filterIds(SyncLogic.annotationIds(localList), Foreign.proofs(doc_settings, self)))
end

function CWNGSync:forgetForeignAnnotationWatermark(ids)
    if type(ids) ~= "table" or #ids == 0 then return end
    local doc_settings = self.ui and self.ui.doc_settings
    if not (doc_settings and doc_settings.saveSetting) then return end
    local Foreign = require("cwng_foreign_annotations")
    local foreign = Foreign.remember(doc_settings, self, ids)
    local kept = Foreign.filterIds(self:readAnnotationWatermark(), foreign)
    if self.readPending and self.writePending then
        local queue = self:readPending()
        local entry = queue[self:getDocumentDigest()]
        local owner = self:accountOwner()
        if entry and (entry.owner == nil or entry.owner == owner) and entry.annotations then
            entry.annotations = Foreign.filterPayload(entry.annotations, foreign)
            self:writePending(queue)
        end
    end
    -- Save immediately, even if the following upload fails. These are not
    -- deletions to retry against the server on this or any later sync.
    doc_settings:saveSetting(ANNOTATION_WATERMARK_KEY, kept)
end

-- Highlights just drawn from the server are known to both sides from that
-- moment. Without them in the watermark, one deleted here before the next
-- push would never be named as deleted, and the next open would draw it again.
function CWNGSync:addToAnnotationWatermark(ids)
    if type(ids) ~= "table" or #ids == 0 then return end
    local doc_settings = self.ui and self.ui.doc_settings
    if not (doc_settings and doc_settings.saveSetting) then return end
    local merged, seen = {}, {}
    for _, list in ipairs({ self:readAnnotationWatermark(), ids }) do
        for _, id in ipairs(list) do
            if not seen[id] then
                seen[id] = true
                merged[#merged + 1] = id
            end
        end
    end
    local Foreign = require("cwng_foreign_annotations")
    doc_settings:saveSetting(ANNOTATION_WATERMARK_KEY, Foreign.filterIds(merged, Foreign.proofs(doc_settings, self)))
end

function CWNGSync:syncAnnotations(interactive)
    if interactive then Reach.tryNow() end
    if not self.settings.sync_annotations then
        if interactive then
            UIManager:show(InfoMessage:new{ text = _("Highlight sync is off."), timeout = 2 })
        end
        return
    end
    if not self.settings.username or not self.settings.password then
        if interactive then promptLogin() end
        return
    end
    if not ensureServerConfigured(self.settings.server) then return end
    if not self:hasCurrentDocument() then
        if interactive then showNoBookMessage() end
        return
    end

    local digest = self:getDocumentDigest()
    if not digest then return end

    local DeviceAnnotations = require("device_annotations")
    local provider = DeviceAnnotations.getProvider(self.ui, digest)
    if not provider then
        if interactive then
            UIManager:show(InfoMessage:new{
                text = _("Highlight sync is unavailable for this document."),
                timeout = 3,
            })
        end
        return
    end

    local CWNGSyncClient = require("CWNGSyncClient")
    local client = CWNGSyncClient:new{
        service_url = self.settings.server .. "/kosync",
        service_spec = self.path .. "/api.json",
    }

    client:pull_annotations(self.settings.username, self.settings.password, digest,
        Device.model, self.device_id,
        function(ok, body)
            if not ok or type(body) ~= "table" then
                if interactive then showSyncError() end
                return
            end
            local remote = body.annotations or {}

            local shared_ids = {}
            for _, a in ipairs(remote) do
                if a.shared == true and a.annotation_id then shared_ids[#shared_ids + 1] = a.annotation_id end
            end
            local doc_settings = self.ui and self.ui.doc_settings
            if #shared_ids > 0 and doc_settings then
                require("cwng_foreign_annotations").forget(doc_settings, self, shared_ids)
            end

            if type(provider.removeForeign) == "function" then
                local cleaned, forgotten, removed = pcall(provider.removeForeign, body.foreign_annotation_ids, self.device_id)
                if not cleaned then return end
                if forgotten and #forgotten > 0 then self:forgetForeignAnnotationWatermark(forgotten) end
                if (removed or 0) > 0 then
                    self:recordOpenedAnnotations()
                    self:refreshLibraryViews({ self:getCurrentDocumentFile() })
                end
            end

            -- Kobo's VolumeID for a CW-synced kepub is the book UUID, which the
            -- server carries in content_id as "<uuid>!!<chapter>".
            local volume_id
            for _, a in ipairs(remote) do
                if a.content_id and a.shared ~= true then
                    volume_id = a.content_id:match("^(.-)!!")
                    if volume_id then break end
                end
            end

            -- Whether we can actually enumerate the device's annotations. When
            -- we cannot, `localList` below is a placeholder, NOT an empty set —
            -- reading it as "the user deleted everything" would destroy the
            -- library (#920). The provider is picked before the pull and read
            -- after it, so the reader can be torn down in between; only the read
            -- itself can answer this, never a capability flag.
            local plan = SyncLogic.planLocalContribution(
                provider, volume_id, self:readAnnotationWatermark())
            local localList = plan.list
            local diff = SyncLogic.diffAnnotations(localList, remote)
            if provider.push_all_local then
                -- Phase 1 native KOReader provider: retries the complete local
                -- set. Server identity/upsert makes this idempotent and avoids
                -- trusting incomparable device clocks.
                diff.send_to_server = localList
            end

            -- Persisted proof also protects direct uploads if an older server
            -- later sends the foreign copy without its reconciliation key.
            local Foreign = require("cwng_foreign_annotations")
            local outgoing = Foreign.filterPayload({ list = diff.send_to_server, deletions = plan.deletions },
                Foreign.proofs(self.ui and self.ui.doc_settings, self))
            diff.send_to_server, plan.deletions = outgoing.list, outgoing.deletions

            -- Every device applies now: KOReader's own annotations off Kobo,
            -- KoboReader.sqlite for a Kobo kepub. The deletions go too, so a
            -- server highlight the user deleted here is not put back.
            local applied, drawn = 0, nil
            if #diff.apply_to_device > 0 or #plan.deletions > 0 then
                local ok_apply, n, ids = pcall(provider.applyToDevice, diff.apply_to_device, volume_id, plan.deletions)
                applied = (ok_apply and n) or 0
                drawn = ok_apply and ids or nil
                self:addToAnnotationWatermark(drawn)
                if applied > 0 then
                    self:recordOpenedAnnotations()
                    self:refreshLibraryViews({ self:getCurrentDocumentFile() })
                end
            end

            -- Name the highlights the user deleted here, by diffing what we last
            -- pushed against what is live now. The server deletes exactly what
            -- it is told and infers nothing from an omission, so this is the
            -- only thing that carries a device-side delete (#905) — and the
            -- reason a second device can no longer wipe the first one's
            -- highlights by simply opening the book (#920).
            local deleted = plan.deletions
            if #diff.send_to_server > 0 or #deleted > 0 then
                client:push_annotations(self.settings.username, self.settings.password, digest,
                    diff.send_to_server, deleted, Device.model, self.device_id,
                    function(ok2, _body2, reason)
                        -- Only once the server has it: a failed push must leave
                        -- the deletion pending, not forget it.
                        if ok2 and plan.may_save_watermark then
                            self:saveAnnotationWatermark(localList)
                            self:addToAnnotationWatermark(drawn)
                        end
                        if interactive then
                            if ok2 then
                                UIManager:show(InfoMessage:new{
                                    text = T(_("Highlights synced: %1 to device, %2 to server."), applied, #diff.send_to_server),
                                    timeout = 4,
                                })
                            else
                                -- Name the reason. On an e-reader, getting
                                -- crash.log off the device is a chore, and a
                                -- push that never reached the server leaves
                                -- nothing in the server log to ask for either
                                -- (#920) -- so the screen is the only place the
                                -- user can read what went wrong.
                                UIManager:show(InfoMessage:new{
                                    text = reason
                                        and T(_("Highlights synced: %1 to device. Server push failed: %2"), applied, reason)
                                        or T(_("Highlights synced: %1 to device. Server push failed."), applied),
                                    timeout = 6,
                                })
                            end
                        end
                    end)
            elseif interactive then
                UIManager:show(InfoMessage:new{
                    text = T(_("Highlights synced: %1 to device."), applied),
                    timeout = 4,
                })
            end
        end)
end

function CWNGSync:onCloseWidget()
    Home.closeFor(self.ui)
    UIManager:unschedule(self.periodic_push_task)
    self.periodic_push_task = nil
    if self.online_retry_task then
        UIManager:unschedule(self.online_retry_task)
        self.online_retry_task = nil
    end
    if self.online_event_task then
        UIManager:unschedule(self.online_event_task)
        self.online_event_task = nil
    end
    if self.place_retry_task then
        UIManager:unschedule(self.place_retry_task)
        self.place_retry_task = nil
    end
end

-- The library folder, setup and automatic sync live in their own files; their
-- functions become plugin methods. A name defined twice is a load error, not a
-- silent override.
for _, mixin in ipairs({ LibraryRuntime, SetupFlow, AutoSync, SleepScreen }) do
    for key, value in pairs(mixin) do
        if type(value) == "function" and key:sub(1, 1) ~= "_" then
            assert(CWNGSync[key] == nil, "CWNGSync: duplicate method " .. key)
            CWNGSync[key] = value
        end
    end
end

return CWNGSync
