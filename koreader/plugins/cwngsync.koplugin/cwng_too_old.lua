-- What this plugin is on a KOReader it can't run on: a menu entry that says so.
-- Without it KOReader drops the plugin and shows nothing at all (#3362).
local InfoMessage = require("ui/widget/infomessage")
local UIManager = require("ui/uimanager")
local WidgetContainer = require("ui/widget/container/widgetcontainer")
local _ = require("cwng_l10n")

local TooOld = WidgetContainer:extend{ name = "cwngsync", is_doc_only = false }

function TooOld:init()
    self.ui.menu:registerToMainMenu(self)
end

function TooOld:addToMainMenu(menu_items)
    menu_items.cwng_progress_sync = {
        text = _("CWNG library"),
        sorting_hint = "tools",
        callback = function()
            UIManager:show(InfoMessage:new{
                text = _("The CWNG library needs KOReader 2025.04 or newer. Please update KOReader."),
            })
        end,
    }
end

return TooOld
