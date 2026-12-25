--[[
Connecting this device to a CWNG server: the screens and calls around
setup.lua's decisions. Mixed into the CWNGSync plugin class by main.lua.
]]

local ButtonDialog = require("ui/widget/buttondialog")
local CWNGSyncClient = require("CWNGSyncClient")
local Device = require("device")
local InfoMessage = require("ui/widget/infomessage")
local InputDialog = require("ui/widget/inputdialog")
local Json = require("json")
local NetworkMgr = require("ui/network/manager")
local PairingScreen = require("cwng_pairing_screen")
local Reach = require("server_reach")
local Setup = require("cwng_setup")
local ServerCapabilities = require("server_capabilities")
local UIManager = require("ui/uimanager")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local util = require("util")
local T = require("ffi/util").template
local _ = require("cwng_l10n")

local SetupFlow = {}

-- Per KOReader session: the welcome is offered once, one pairing at a time, and
-- a refused sign-in is asked about once.
local session = { welcomed = false, pairing = nil, refused = false, refusal_asked = false }

local function hostOf(server)
    return (server or ""):match("^https?://([^/]+)") or server
end

local function newClient(plugin, server)
    Reach.tryNow()
    return CWNGSyncClient:new{
        service_url = server .. "/kosync",
        service_spec = plugin.path .. "/api.json",
    }
end

-- Make the library the home screen, once. Later changes the reader makes to
-- any of these settings are theirs to keep. What each setting was before is
-- kept, so turning the library off gives it back.
function SetupFlow:applyReaderDefaults()
    local root = self:getBooksFolder()
    if root and not util.directoryExists(root) then util.makePath(root) end
    if not G_reader_settings:isTrue("cwngsync_reader_defaults_applied") and root then
        local previous = {}
        for key, value in pairs(Setup.readerDefaults(root)) do
            previous[key] = { value = G_reader_settings:readSetting(key) }
            G_reader_settings:saveSetting(key, value)
        end
        G_reader_settings:saveSetting("cwngsync_reader_defaults_previous", previous)
        local coverbrowser = self.ui and self.ui.coverbrowser
        if coverbrowser and coverbrowser.setDisplayMode then
            pcall(coverbrowser.setDisplayMode, coverbrowser, "mosaic_image")
        end
        local ok, BookInfoManager = pcall(require, "bookinfomanager")
        if ok and BookInfoManager and BookInfoManager.saveSetting then
            if not coverbrowser then
                pcall(BookInfoManager.saveSetting, BookInfoManager, "filemanager_display_mode", "mosaic_image")
            end
            pcall(BookInfoManager.saveSetting, BookInfoManager, "show_progress_in_mosaic", true)
        end
        G_reader_settings:makeTrue("cwngsync_reader_defaults_applied")
    end
    pcall(G_reader_settings.flush, G_reader_settings)
    self:showLibrary()
end

-- The library is turned off: each setting applyReaderDefaults changed goes
-- back to what it was, unless the reader has changed it since (#2329).
function SetupFlow:restoreReaderDefaults()
    local previous = G_reader_settings:readSetting("cwngsync_reader_defaults_previous")
    if type(previous) ~= "table" then return end
    local ours = Setup.readerDefaults(self:getBooksFolder())
    for key, before in pairs(previous) do
        if ours[key] ~= nil and G_reader_settings:readSetting(key) == ours[key] then
            if type(before) == "table" and before.value ~= nil then
                G_reader_settings:saveSetting(key, before.value)
            else
                G_reader_settings:delSetting(key)
            end
        end
    end
    G_reader_settings:delSetting("cwngsync_reader_defaults_previous")
    G_reader_settings:delSetting("cwngsync_reader_defaults_applied")
    pcall(G_reader_settings.flush, G_reader_settings)
end

function SetupFlow:showLibrary()
    local root = self:getBooksFolder()
    local chooser = self.ui and self.ui.file_chooser
    if root and chooser and chooser.changeToPath and util.directoryExists(root) then
        chooser:changeToPath(root)
    end
    self:showHome()
end

-- Verify credentials with the server, then keep them and turn everything on.
-- on_done(ok, why) with why = "rejected" (the server said no) or
-- "unreachable" (no answer).
function SetupFlow:connectWith(config, how, on_done)
    local client = newClient(self, config.server)
    Device:setIgnoreInput(true)
    local called, authorized, body, reason = pcall(client.authorize, client, config.username, config.password)
    Device:setIgnoreInput(false)
    if not called or not authorized then
        if called and reason == nil and self.settings.server == config.server then
            ServerCapabilities.remember(self.settings, body)
            G_reader_settings:saveSetting(self.settings_key, self.settings)
            if self.checkBuiltinProgressSync then self:checkBuiltinProgressSync() end
        end
        local why = (called and reason == nil) and "rejected" or "unreachable"
        logger.warn("CWNGSync: connection check failed", how, why, called and reason or authorized)
        if on_done then on_done(false, why) end
        return
    end
    if (self.settings.server ~= config.server or self.settings.username ~= config.username)
        and self.restoreSleepScreen and not self:restoreSleepScreen() then
        if on_done then on_done(false, "unreachable") end
        return
    end
    if self.settings.server ~= config.server or self.settings.username ~= config.username
            or self.settings.password ~= config.password then
        self:prepareConnectionChange()
    end
    self.settings.server = config.server
    ServerCapabilities.remember(self.settings, body)
    if self.checkBuiltinProgressSync then self:checkBuiltinProgressSync() end
    self.settings.username = config.username
    self.settings.password = config.password
    self.settings.library_enabled = true
    self.settings.welcome_dismissed = nil
    self:signInAccepted()
    Setup.applyPluginDefaults(self.settings)
    G_reader_settings:saveSetting(self.settings_key, self.settings)
    self:registerEvents()
    self:applyReaderDefaults()
    UIManager:show(InfoMessage:new{
        text = T(_("Connected to %1.\n\nYour library is being added now. Covers appear as they arrive; tap any book to read it."),
            hostOf(config.server)),
        timeout = 6,
    })
    logger.info("CWNGSync: connected via", how, "to", hostOf(config.server))
    self:syncLibrary({
        force = true,
        after_setup = true,
        on_done = function()
            self:syncDeviceCapabilities(false, false)
            self:collectDeliveries(false, false)
        end,
    })
    if on_done then on_done(true) end
end

-- A plugin downloaded ready-made from the website carries setup.json. It is a
-- secret, so it is deleted as soon as it has been used or found unusable.
function SetupFlow:importSetupBundle()
    local path = self.path .. "/" .. Setup.BUNDLE_FILE
    if lfs.attributes(path, "mode") ~= "file" then return false end
    if self:isConfigured() then
        os.remove(path)
        return false
    end
    local handle = io.open(path, "rb")
    local text = handle and handle:read("*a")
    if handle then handle:close() end
    local config, reason = Setup.parseBundle(text, Json.decode)
    if not config then
        os.remove(path)
        logger.warn("CWNGSync: setup file unusable", reason)
        UIManager:show(InfoMessage:new{
            text = _("The setup file inside the CWNG plugin could not be used. Connect with a code instead: Tools ▸ CWNG library ▸ Connect this device."),
        })
        return false
    end
    if not NetworkMgr:isConnected() then
        -- Ask for Wi-Fi once; if that is declined, the file stays and the
        -- next connection (onNetworkConnected) finishes the job.
        session.bundle_pending = true
        if not session.bundle_asked then
            session.bundle_asked = true
            NetworkMgr:runWhenConnected(function() self:importSetupBundle() end)
        end
        return true
    end
    session.bundle_pending = false
    self:connectWith(config, "ready-made plugin", function(ok, why)
        if ok then
            os.remove(path)
        elseif why == "rejected" then
            os.remove(path)
            UIManager:show(InfoMessage:new{
                text = _("This ready-made plugin's sign-in was switched off on the website. Download a new one, or connect with a code: Tools ▸ CWNG library ▸ Connect this device."),
            })
        else
            session.bundle_pending = true
        end
    end)
    return true
end

function SetupFlow:bundlePending()
    return session.bundle_pending == true
end

-- First start without a connection: offer the ways in, once per session.
function SetupFlow:maybeWelcome()
    if session.welcomed or self:isConfigured() or self.settings.welcome_dismissed then return end
    if self.ui and self.ui.document then return end
    session.welcomed = true
    self:showConnectChoices()
end

-- The server answered 401 to the sign-in this device has: it was copied from
-- the old cwasync plugin, or the password was changed or removed since. Trying
-- again won't help, so say so once and offer to connect. It is only a
-- question: the sign-in stays, in case the server was wrong.
function SetupFlow:signInRefused()
    if session.pairing or not self:isConfigured() then return end
    session.refused = true
    UIManager:nextTick(function() self:askAboutRefusedSignIn() end)
end

-- Not over an open book: the file browser asks when it is closed.
function SetupFlow:askAboutRefusedSignIn()
    if not session.refused or session.refusal_asked then return end
    if self.ui and self.ui.document then return end
    session.refusal_asked = true
    self:showConnectChoices(T(_("%1 did not accept this device's sign-in, so nothing is syncing.\n\nConnect again:"),
        hostOf(self.settings.server)))
end

-- A sign-in worked, so a later refusal is news again.
function SetupFlow:signInAccepted()
    session.refused, session.refusal_asked = false, false
end

function SetupFlow:showConnectChoices(refused)
    local dialog
    dialog = ButtonDialog:new{
        title = refused or _("Read your CWNG library on this device.\n\nChoose how to connect:"),
        title_align = "center",
        buttons = {
            {{
                text = _("Connect with a code (easiest)"),
                callback = function()
                    UIManager:close(dialog)
                    self:startPairing()
                end,
            }},
            {{
                text = _("Sign in with username and password"),
                callback = function()
                    UIManager:close(dialog)
                    self:askServer(function(server)
                        self:login(nil, function(username, password)
                            self:connectWith({ server = server, username = username, password = password },
                                "sign-in", function(ok, why)
                                    if ok then return end
                                    UIManager:show(InfoMessage:new{
                                        text = why == "rejected"
                                            and _("That username or password was not accepted. Try again from Tools ▸ CWNG library ▸ Connect this device.")
                                            or T(_("Could not reach %1. Check the address and that this device is on Wi-Fi."), hostOf(server)),
                                    })
                                end)
                        end)
                    end)
                end,
            }},
            {{
                text = _("Not now"),
                callback = function() UIManager:close(dialog) end,
            }},
            not refused and {{
                text = _("Don't ask again"),
                callback = function()
                    UIManager:close(dialog)
                    self.settings.welcome_dismissed = true
                end,
            }} or nil,
        },
    }
    UIManager:show(dialog)
end

-- Ask for the server address, offering the one already known, then continue.
function SetupFlow:askServer(continue)
    local dialog
    dialog = InputDialog:new{
        title = _("Your CWNG address"),
        description = _("The address you open CWNG at in a browser, for example books.example.com or explicitly http://192.168.1.20:8083 for plain HTTP."),
        input = self.last_typed_server or self.settings.server or "",
        input_hint = "books.example.com",
        buttons = {{
            {
                text = _("Cancel"),
                id = "close",
                callback = function() UIManager:close(dialog) end,
            },
            {
                text = _("Continue"),
                is_enter_default = true,
                callback = function()
                    local typed = dialog:getInputText()
                    local server = Setup.normalizeServer(typed)
                    if not server then
                        UIManager:show(InfoMessage:new{
                            text = _("That doesn't look like a web address. Type it the way you would in a browser."),
                            timeout = 4,
                        })
                        return
                    end
                    if self.settings.server ~= server and self.restoreSleepScreen and not self:restoreSleepScreen() then return end
                    UIManager:close(dialog)
                    self.last_typed_server = typed
                    continue(server)
                end,
            },
        }},
    }
    UIManager:show(dialog)
    dialog:onShowKeyboard()
end

local function stopPairing(pairing)
    if not pairing or pairing.stopped then return end
    pairing.stopped = true
    if pairing.poll_task then UIManager:unschedule(pairing.poll_task) end
    if pairing.screen then UIManager:close(pairing.screen) end
    if session.pairing == pairing then session.pairing = nil end
end

function SetupFlow:startPairing()
    if session.pairing then return end
    NetworkMgr:runWhenConnected(function()
        self:askServer(function(server) self:requestPairing(server) end)
    end)
end

function SetupFlow:requestPairing(server)
    local client = newClient(self, server)
    local pairing = { server = server }
    session.pairing = pairing
    client:pair_start(Device.model, self.device_id, function(ok, body, reason)
        if pairing.stopped then return end
        if not ok or type(body) ~= "table" or type(body.device_code) ~= "string"
                or type(body.user_code) ~= "string" then
            stopPairing(pairing)
            local text
            local status = CWNGSyncClient.statusOf(reason)
            if status == 409 then
                text = T(_("%1 cannot approve devices by code yet. Choose Sign in with username and password instead."),
                    hostOf(server))
            elseif status == 404 or status == 405 then
                text = T(_("%1 did not accept a pairing request. If that is your CWNG address, it may be too old to pair by code: choose Sign in with username and password instead."),
                    hostOf(server))
            else
                text = T(_("Could not start pairing with %1: %2\n\nCheck the address, and that KOReader sync is switched on in CWNG's settings."),
                    hostOf(server), CWNGSyncClient.plainReason(reason))
            end
            UIManager:show(InfoMessage:new{ text = text })
            return
        end
        local expires_at = os.time() + (tonumber(body.expires_in) or 600)
        local interval = math.max(3, tonumber(body.interval) or 5)
        local link = type(body.verify_url_complete) == "string" and body.verify_url_complete:match("^https?://")
            and body.verify_url_complete or Setup.verifyLink(body.verify_url, server, body.user_code)
        -- What to type in a browser. It adds http:// to an address typed
        -- without one, so only that is left out: an https-only server refuses it.
        local address = (type(body.verify_url) == "string" and body.verify_url:match("^https?://")
            and body.verify_url or (server .. "/pair")):gsub("^http://", "")
        pairing.screen = PairingScreen:new{
            link = link,
            code = body.user_code,
            address = address,
            on_cancel = function() stopPairing(pairing) end,
        }
        UIManager:show(pairing.screen)

        -- A slow or unsteady connection is waited out for as long as the code
        -- lives: the reader may still be approving it. Only then is the last
        -- answer, or the lack of one, what the reader is told.
        local out_of_contact = false
        pairing.poll_task = function()
            if pairing.stopped then return end
            if os.time() > expires_at then
                stopPairing(pairing)
                UIManager:show(InfoMessage:new{ text = out_of_contact
                    and T(_("Lost contact with %1 while waiting for approval. Choose Connect this device to try again."),
                        hostOf(server))
                    or _("The code expired. Choose Connect this device to get a new one.") })
                return
            end
            client:pair_poll(body.device_code, function(poll_ok, poll_body, poll_reason)
                if pairing.stopped then return end
                local outcome = Setup.pairingOutcome(poll_ok, poll_body, poll_reason, server)
                if outcome.state == "approved" then
                    stopPairing(pairing)
                    self:connectWith(outcome.credentials, "pairing", function(connected)
                        if not connected then
                            UIManager:show(InfoMessage:new{
                                text = _("Approved, but signing in failed. Try Connect this device again."),
                            })
                        end
                    end)
                elseif outcome.state == "denied" then
                    stopPairing(pairing)
                    UIManager:show(InfoMessage:new{ text = _("The request was declined on the website.") })
                elseif outcome.state == "expired" then
                    stopPairing(pairing)
                    UIManager:show(InfoMessage:new{ text = _("The code expired. Choose Connect this device to get a new one.") })
                else
                    out_of_contact = outcome.state == "error"
                    if outcome.state == "slow_down" then
                        interval = math.max(interval + 5, outcome.interval or 0)
                    end
                    UIManager:scheduleIn(interval, pairing.poll_task)
                end
            end)
        end
        UIManager:scheduleIn(interval, pairing.poll_task)
    end)
end

-- Forget this device's connection. The library folder and every downloaded
-- book stay; only the sign-in goes.
function SetupFlow:disconnect()
    if self.restoreSleepScreen and not self:restoreSleepScreen() then
        UIManager:show(InfoMessage:new{ text = _("Could not restore your previous sleep screen. Try again."), timeout = 5 })
        return false
    end
    self:prepareConnectionChange()
    self.settings.password = nil
    self.settings.username = nil
    G_reader_settings:saveSetting(self.settings_key, self.settings)
    pcall(G_reader_settings.flush, G_reader_settings)
    self:registerEvents()
    UIManager:show(InfoMessage:new{
        text = _("This device is disconnected from CWNG. Your downloaded books stay on it."),
        timeout = 4,
    })
    return true
end

return SetupFlow
