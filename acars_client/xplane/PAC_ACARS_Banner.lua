-- PAC ACARS banner for X-Plane (FlyWithLua NG)                                       PAC ACARS 1.4.3
--
-- Shows important messages from the PAC company ACARS printer at the top of the X-Plane screen, with a chime:
-- the loadsheet when you start tracking, stand or gate changes, reroutes and diversions. Click the banner to read the
-- whole message. Everything else stays in the Printer panel of the PAC ACARS app.
--
-- It only talks to PAC ACARS on this PC (http://127.0.0.1:5070). Nothing is sent anywhere else, and it does nothing
-- while PAC ACARS isn't running.
--
-- X-Plane never waits for it: each check is sent and read a little at a time, a few microseconds per frame, so the
-- sim never pauses (1.4.2 waited for the answer and froze X-Plane for a moment every 3 seconds).
--
-- Install: put this file and pac_chime.wav in  X-Plane\Resources\plugins\FlyWithLua\Scripts\
-- Turn it off: FlyWithLua > Macros > "PAC ACARS: banner on/off", or delete the file.

local HOST, PORT = "127.0.0.1", 5070
local FEED  = "/api/printer.txt"
local READ  = "/api/printer/read?id="
local POLL_S = 3          -- how often to ask PAC ACARS
local GIVE_UP_S = 2       -- a check that hasn't finished by then is dropped (the next one starts on time)
local SHOW_S = 25         -- how long a banner stays up if you don't click it
local W, H  = 560, 54     -- banner size in pixels

local ok_socket, socket = pcall(require, "socket")
if not ok_socket or not socket.tcp then
    logMsg("PAC ACARS banner: FlyWithLua's network module isn't available, so the banner can't run.")
    return
end

local chime = nil
if load_WAV_file then
    local f = io.open(SCRIPT_DIRECTORY .. "pac_chime.wav", "rb")
    if f then f:close(); chime = load_WAV_file(SCRIPT_DIRECTORY .. "pac_chime.wav") end
end

pac_banner_on = true
local tick, shown, banner, banner_until, wnd, wnd_item = 0, {}, nil, 0, nil, nil
local last_items = {}

local function parse(body)
    local items, cur = {}, nil
    for line in (body .. "\n"):gmatch("(.-)\n") do
        local id, imp, rd, z, from, title = line:match("^@@ ([^|]*)|([01])|([01])|([^|]*)|([^|]*)|(.*)$")
        if id then
            cur = { id = id, important = imp == "1", read = rd == "1", z = z, from = from, title = title, lines = {} }
            items[#items + 1] = cur
        elseif cur then
            cur.lines[#cur.lines + 1] = line
        end
    end
    for _, it in ipairs(items) do
        while #it.lines > 0 and it.lines[#it.lines] == "" do it.lines[#it.lines] = nil end
        it.text = table.concat(it.lines, "\n")
    end
    return items
end

local function headline(it)
    local t = it.title ~= "" and it.title or (it.text:match("^[^\n]*") or "")
    t = t:gsub("%s+", " ")
    if #t > 58 then t = t:sub(1, 56) .. "..." end
    return t
end

-- ---------------------------------------------------------------- talking to PAC ACARS without ever waiting
-- One request at a time. Every call below uses a zero timeout: it does what it can right now and returns, and the
-- next frame carries on. Plain HTTP/1.0, so PAC ACARS closes the connection when the answer is complete.
local queue, req = {}, nil

local function finish(r, ok, body)
    if r.conn then pcall(function() r.conn:close() end) end
    req = nil
    if ok and r.done then r.done(body) end
end

local function start(r)
    local c = socket.tcp()
    c:settimeout(0)
    local res, err = c:connect(HOST, PORT)
    if not res and err ~= "timeout" and err ~= "Operation already in progress" then
        pcall(function() c:close() end)            -- PAC ACARS isn't running: try again at the next check
        return
    end
    r.conn, r.sent, r.buf, r.began = c, false, {}, os.clock()
    req = r
end

local function step()
    if not req then
        if #queue > 0 then start(table.remove(queue, 1)) end
        return
    end
    local r = req
    if os.clock() - r.began > GIVE_UP_S then return finish(r, false) end
    if not r.sent then
        local _, writable = socket.select(nil, { r.conn }, 0)
        if not writable or #writable == 0 then return end
        local n, err = r.conn:send(r.method .. " " .. r.path .. " HTTP/1.0\r\nHost: " .. HOST .. "\r\nContent-Length: 0\r\n\r\n")
        if not n then return finish(r, false) end
        r.sent = true
        return
    end
    local data, err, partial = r.conn:receive(8192)
    local got = data or partial
    if got and #got > 0 then r.buf[#r.buf + 1] = got end
    if err == "closed" then
        local raw = table.concat(r.buf)
        local code = tonumber(raw:match("^HTTP/%d%.%d (%d%d%d)"))
        local body = raw:match("\r\n\r\n(.*)$") or ""
        return finish(r, code == 200, body)
    elseif err and err ~= "timeout" then
        return finish(r, false)
    end
end

local function on_feed(body)
    last_items = parse(body)
    if banner and os.time() < banner_until then return end
    -- newest first: the newest important message not read yet and not already shown in this X-Plane session
    for _, it in ipairs(last_items) do
        if it.important and not it.read and not shown[it.id] then
            shown[it.id] = true
            banner, banner_until = it, os.time() + SHOW_S
            if chime and play_sound then play_sound(chime) end
            return
        end
    end
end

function pac_banner_poll()
    if not pac_banner_on then return end
    tick = tick + 1
    if tick % POLL_S ~= 0 or req or #queue > 0 then return end
    queue[#queue + 1] = { method = "GET", path = FEED, done = on_feed }
end

function pac_banner_frame()
    step()
end

local function box()
    local x1 = math.floor((SCREEN_WIDTH - W) / 2)
    local y2 = SCREEN_HIGHT - 70
    return x1, y2 - H, x1 + W, y2
end

function pac_banner_draw()
    if not banner then return end
    if os.time() > banner_until then banner = nil; return end
    local x1, y1, x2, y2 = box()
    XPLMSetGraphicsState(0, 0, 0, 1, 1, 0, 0)
    graphics.set_color(0.07, 0.08, 0.10, 0.92)
    graphics.draw_rectangle(x1, y1, x2, y2)
    graphics.set_color(1.0, 0.78, 0.27, 1.0)          -- PAC amber edge: something needs your attention
    graphics.draw_rectangle(x1, y1, x1 + 5, y2)
    draw_string(x1 + 16, y2 - 20, "PAC ACARS  " .. banner.z .. "  " .. banner.from, 1.0, 0.78, 0.27)
    draw_string(x1 + 16, y2 - 40, headline(banner), "white")
    draw_string(x2 - 92, y1 + 8, "click to read", 0.6, 0.62, 0.66)
end

local function read_text(it)
    return "PAC ACARS  " .. it.z .. "  " .. it.from .. (it.title ~= "" and ("\n" .. it.title) or "") .. "\n\n" .. it.text
end

function pac_banner_window(_)
    if wnd_item then imgui.TextUnformatted(read_text(wnd_item)) end
end

function pac_banner_window_closed(_)
    wnd = nil
end

local function open_item(it)
    if not it then return end
    table.insert(queue, 1, { method = "POST", path = READ .. it.id })   -- marked read in PAC ACARS too
    it.read = true
    wnd_item = it
    if float_wnd_create then
        if not wnd then
            wnd = float_wnd_create(620, 460, 1, true)
            float_wnd_set_imgui_builder(wnd, "pac_banner_window")
            float_wnd_set_onclose(wnd, "pac_banner_window_closed")
        end
        float_wnd_set_title(wnd, "PAC ACARS  " .. it.from .. "  " .. it.z)
    else
        -- an older FlyWithLua without floating windows: the message goes to the FlyWithLua log instead
        logMsg(read_text(it))
    end
end

function pac_banner_click()
    if not banner or MOUSE_STATUS ~= "down" then return end
    local x1, y1, x2, y2 = box()
    if MOUSE_X >= x1 and MOUSE_X <= x2 and MOUSE_Y >= y1 and MOUSE_Y <= y2 then
        local it = banner
        banner = nil
        open_item(it)
        RESUME_MOUSE_CLICK = true                     -- the click was for the banner, not the cockpit behind it
    end
end

function pac_open_latest()
    open_item(last_items[1])
end

function pac_banner_set(on)
    pac_banner_on = on
    if not on then banner = nil end
end

do_often("pac_banner_poll()")
do_every_frame("pac_banner_frame()")
do_every_draw("pac_banner_draw()")
do_on_mouse_click("pac_banner_click()")
add_macro("PAC ACARS: banner on/off", "pac_banner_set(true)", "pac_banner_set(false)", "activate")
add_macro("PAC ACARS: read latest message", "pac_open_latest()")
create_command("PAC/ACARS/read_latest", "PAC ACARS: read the latest company message", "pac_open_latest()", "", "")
