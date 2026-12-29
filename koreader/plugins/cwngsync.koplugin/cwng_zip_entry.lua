--[[
Reads one small file out of a zip on a KOReader without ffi/archiver, which
came with 2025.08 (#3362). Made for the covers our server writes: the entry is
near the front and its sizes stand before its data.
--]]

local ZipEntry = {}
local libz

local function number(s, at, bytes)
    local n = 0
    for i = bytes - 1, 0, -1 do n = n * 256 + s:byte(at + i) end
    return n
end

-- A zip holds bare deflate data and zlib's uncompress() wants a header and a
-- checksum around it. With a made-up checksum it still unpacks everything and
-- then complains, so its answer is ignored and the zip's own CRC decides.
local function inflate(data, size, crc)
    local ffi = require("ffi")
    if not libz then
        require("ffi/zlib")
        libz = ffi.loadlib and ffi.loadlib("z", 1) or ffi.load("libs/libz.so.1")
    end
    local wrapped = "\120\156" .. data .. "\0\0\0\0"
    local buffer = ffi.new("uint8_t[?]", size)
    local length = ffi.new("unsigned long[1]", size)
    libz.uncompress(buffer, length, wrapped, #wrapped)
    if tonumber(libz.crc32(0, buffer, size)) ~= crc then return nil end
    return ffi.string(buffer, size)
end

function ZipEntry.read(path, name)
    local file = io.open(path, "rb")
    if not file then return nil end
    local ok, content = pcall(function()
        while true do
            local head = file:read(30)
            if not head or #head < 30 or head:sub(1, 4) ~= "PK\3\4" then return nil end
            local method, crc = number(head, 9, 2), number(head, 15, 4)
            local packed, size = number(head, 19, 4), number(head, 23, 4)
            local entry = file:read(number(head, 27, 2))
            file:seek("cur", number(head, 29, 2))
            if entry == name then
                local data = file:read(packed)
                if method == 0 then return data end
                return method == 8 and inflate(data, size, crc) or nil
            end
            file:seek("cur", packed)
        end
    end)
    file:close()
    return ok and content or nil
end

return ZipEntry
