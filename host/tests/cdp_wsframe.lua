local dir = (arg and arg[0] or ""):match("^(.*)/[^/]*$") or "."
package.path = dir .. "/stubs/?.lua;" .. package.path
local T = require("testlib"); T.setup()

local ws = require("luna.wsframe")

T.test("rfc6455 handshake vector", function()
  T.eq(ws.accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
end)

T.test("sha1/base64 vectors", function()
  T.eq(ws.sha1_hex(""), "da39a3ee5e6b4b0d3255bfef95601890afd80709")
  T.eq(ws.sha1_hex("abc"), "a9993e364706816aba3e25717850c26c9cd0d89d")
  T.eq(ws.sha1_hex(string.rep("a", 1000)), "291e9a6c66994949b57ba5e650361e98fc36b1ba")
  T.eq(ws.b64encode("f"), "Zg==")
  T.eq(ws.b64encode("fo"), "Zm8=")
  T.eq(ws.b64encode("foo"), "Zm9v")
  T.eq(ws.b64encode("foobar"), "Zm9vYmFy")
end)

T.test("handshake_ok checks accept key and status", function()
  local key = "dGhlIHNhbXBsZSBub25jZQ=="
  local good = "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=\r\n"
  T.ok(ws.handshake_ok(good, key))
  T.ok(not ws.handshake_ok(good:gsub("s3pP", "XXXX"), key))
  T.ok(not ws.handshake_ok(good:gsub("101", "200"), key))
  T.eq(#ws.new_key(), 24)
end)

T.test("masked client frame round trip (RFC example)", function()
  -- RFC 6455 5.7: masked "Hello"
  local f = ws.encode(1, "Hello", { key = "\55\250\33\61" })
  T.eq(f, "\129\133\55\250\33\61\127\159\77\81\88")
  local p = ws.parser()
  local m = assert(p:feed(f))
  T.eq(#m, 1); T.eq(m[1].opcode, 1); T.eq(m[1].payload, "Hello")
end)

T.test("unmasked server frame, byte-by-byte feed", function()
  local f = ws.encode(1, "Hello", { mask = false })
  T.eq(f, "\129\5Hello")
  local p = ws.parser()
  local got
  for i = 1, #f do
    local m = assert(p:feed(f:sub(i, i)))
    if #m > 0 then got = m[1] end
  end
  T.eq(got.payload, "Hello")
end)

T.test("16-bit and 64-bit lengths", function()
  local mid = string.rep("x", 300)
  local f = ws.encode(2, mid, { mask = false })
  T.eq(f:byte(2), 126); T.eq(#f, 4 + 300)
  local big = string.rep("\0\255", 40000)   -- 80000 bytes -> 127 form
  local f2 = ws.encode(1, big)
  T.eq(f2:byte(2), 0x80 | 127)
  local m = assert(ws.parser():feed(f2))
  T.eq(m[1].payload, big)
  local m2 = assert(ws.parser():feed(ws.encode(1, big, { mask = false })))
  T.eq(#m2[1].payload, 80000)
end)

T.test("64-bit length header parsed and size limit enforced", function()
  local p = ws.parser({ max_message = 1000 })
  local hdr = "\129\127" .. string.pack(">I8", 5000)
  local m, err = p:feed(hdr)
  T.ok(m == nil and err, "oversized frame must fail")
  local p2 = ws.parser()
  local m2 = assert(p2:feed("\129\127" .. string.pack(">I8", 3) .. "abc"))
  T.eq(m2[1].payload, "abc")
end)

T.test("fragmentation with interleaved ping", function()
  local p = ws.parser()
  local data = ws.encode(1, "Hel", { mask = false, fin = false })
    .. ws.encode(9, "p", { mask = false })
    .. ws.encode(0, "lo ", { mask = false, fin = false })
    .. ws.encode(0, "world", { mask = false })
  local m = assert(p:feed(data))
  T.eq(#m, 2)
  T.eq(m[1].opcode, 9); T.eq(m[1].payload, "p")
  T.eq(m[2].opcode, 1); T.eq(m[2].payload, "Hello world")
end)

T.test("protocol violations", function()
  T.ok(not ws.parser():feed("\0\0"), "stray continuation")
  T.ok(not ws.parser():feed("\209\0"), "rsv bit")
  T.ok(not ws.parser():feed("\9\0"), "fragmented control (fin=0, ping)")
  T.ok(not ws.parser():feed("\137\126\0\200"), "oversize control")
  T.ok(not ws.parser():feed(ws.encode(1, "a", { mask = false, fin = false }) .. ws.encode(1, "b", { mask = false })), "new msg mid-fragment")
end)

T.test("close frame", function()
  local m = assert(ws.parser():feed(ws.encode(8, "\3\232", { mask = false })))
  T.eq(m[1].opcode, 8)
end)

T.test("split at every byte, multi-frame chunks, big payloads", function()
  local big = string.rep("x", 70000)
  local frames = ws.encode(1, "a", { mask = false }) .. ws.encode(1, string.rep("y", 300), { mask = false })
  for cut = 1, #frames - 1 do
    local p = ws.parser()
    local m1 = assert(p:feed(frames:sub(1, cut)))
    local m2 = assert(p:feed(frames:sub(cut + 1)))
    T.eq(#m1 + #m2, 2, "cut " .. cut)
  end
  local p = ws.parser()
  local m = assert(p:feed(ws.encode(1, big, { mask = false }) .. ws.encode(1, "z", { mask = false })))
  T.eq(#m, 2); T.eq(#m[1].payload, 70000)
  local mb = string.rep("q", 1048576)
  p = ws.parser()
  local data, out = ws.encode(1, mb), {}
  for i = 1, #data, 4099 do
    for _, x in ipairs(assert(p:feed(data:sub(i, i + 4098)))) do out[#out + 1] = x end
  end
  T.eq(#out, 1); T.ok(out[1].payload == mb)
end)

T.test("chunked large frame preserves surrounding messages without recopying its prefix", function()
  local p = ws.parser()
  local ping = ws.encode(ws.OP_PING, "p", { mask = false })
  local bytes = string.rep("\0abc\255", 15000)
  local frame = ws.encode(ws.OP_BINARY, bytes, { key = "1234", fin = false })
  local tail = ws.encode(ws.OP_CONT, "end", { mask = false })
  local leading = assert(p:feed(ping .. frame:sub(1, 1)))
  T.eq(#leading, 1); T.eq(leading[1].opcode, ws.OP_PING)
  -- Split the extended-length header, trickle tiny reads, then cross several
  -- block boundaries. buf is header/small-frame scratch, not the growing body.
  for i = 2, 1031 do T.eq(#assert(p:feed(frame:sub(i, i))), 0) end
  for i = 1032, #frame - 1, 665 do
    T.eq(#assert(p:feed(frame:sub(i, math.min(i + 664, #frame - 1)))), 0)
    T.ok(#p.buf < 8192, "large partial body copied into flat scratch")
  end
  T.eq(#assert(p:feed("")), 0)
  local middle = assert(p:feed(frame:sub(-1) .. ping .. tail:sub(1, 1)))
  T.eq(#middle, 1); T.eq(middle[1].opcode, ws.OP_PING)
  local final = assert(p:feed(tail:sub(2) .. ping))
  T.eq(#final, 2); T.eq(final[1].opcode, ws.OP_BINARY)
  T.eq(final[1].payload, bytes .. "end"); T.eq(final[2].opcode, ws.OP_PING)
end)

T.test("chunked 512 KiB frame keeps Lua heap growth bounded", function()
  local data = string.rep(string.rep("abcdefghijklmnop", 256), 128)
  local wire = ws.encode(ws.OP_BINARY, data, { mask = false })
  local p = ws.parser()
  local gc = collectgarbage
  local running = gc("isrunning")
  if running then gc("collect") end
  gc("stop")
  local ok, seen, received, kib = pcall(function()
    local before = gc("count")
    local count, last = 0, nil
    for i = 1, #wire, 4096 do
      local msgs = assert(p:feed(wire:sub(i, i + 4095)))
      count = count + #msgs
      if #msgs > 0 then last = msgs[#msgs] end
    end
    return count, last, gc("count") - before
  end)
  gc(running and "restart" or "stop")
  T.ok(ok, tostring(seen))
  T.eq(seen, 1)
  T.eq(received.opcode, ws.OP_BINARY)
  T.ok(received.payload == data, "chunked payload must round-trip")
  -- No timings: bundled Lua measured about 2 MiB with GC paused. Recopying
  -- the whole unfinished frame after every read takes about 34 MiB.
  T.ok(kib < 8192, ("512 KiB frame grew the paused-GC Lua heap by %.0f KiB"):format(kib))
end)

T.test("chunked unmasked message preserves following frames and close", function()
  local data = string.rep("\0abc\255", 16000)
  local frame = ws.encode(ws.OP_BINARY, data, { mask = false })
  local next_frame = ws.encode(ws.OP_TEXT, "tail", { mask = false })
  local ping = ws.encode(ws.OP_PING, "p", { mask = false })
  local close = ws.encode(ws.OP_CLOSE, "\3\232", { mask = false })
  -- Split within the length header, exactly after it, and after some payload.
  -- A preceding frame keeps the initial parser position away from byte one.
  for _, cut in ipairs({1, 7, 10, 4096}) do
    local p = ws.parser()
    local first = assert(p:feed(ping .. frame:sub(1, cut)))
    T.eq(#first, 1); T.eq(first[1].opcode, ws.OP_PING)
    T.eq(#assert(p:feed(frame:sub(cut + 1, 16384))), 0)
    T.eq(#assert(p:feed("")), 0)
    local completed = assert(p:feed(frame:sub(16385) .. ping .. next_frame:sub(1, 1)))
    T.eq(#completed, 2)
    T.eq(completed[1].opcode, ws.OP_BINARY); T.ok(completed[1].payload == data)
    T.eq(completed[2].opcode, ws.OP_PING); T.eq(completed[2].payload, "p")
    local trailing = assert(p:feed(next_frame:sub(2) .. close))
    T.eq(#trailing, 2)
    T.eq(trailing[1].opcode, ws.OP_TEXT); T.eq(trailing[1].payload, "tail")
    T.eq(trailing[2].opcode, ws.OP_CLOSE); T.eq(trailing[2].payload, "\3\232")
  end
end)

T.test("coalesced large messages keep order when the following body is partial", function()
  local text = string.rep("abcdefgh", 1024)
  local binary = string.rep("\0\255", 8192)
  local one = ws.encode(ws.OP_TEXT, text, { mask = false })
  local two = ws.encode(ws.OP_BINARY, binary, { mask = false })
  local p = ws.parser()
  T.eq(#assert(p:feed(one:sub(1, 1024))), 0)
  local first = assert(p:feed(one:sub(1025) .. two:sub(1, 2048)))
  T.eq(#first, 1); T.eq(first[1].opcode, ws.OP_TEXT); T.ok(first[1].payload == text)
  local second = assert(p:feed(two:sub(2049)))
  T.eq(#second, 1); T.eq(second[1].opcode, ws.OP_BINARY); T.ok(second[1].payload == binary)
end)

T.test("large chunked frames preserve fragment and terminal limit checks", function()
  local data = string.rep("a", 9216)
  local other = ws.encode(ws.OP_TEXT, data, { mask = false })
  local fragmented = ws.encode(ws.OP_TEXT, data, { mask = false, fin = false })
  local ending = ws.encode(ws.OP_CONT, "b", { mask = false })
  local p = ws.parser({ max_message = #data + 1 })
  T.eq(#assert(p:feed(fragmented:sub(1, 21))), 0)
  local joined = assert(p:feed(fragmented:sub(22) .. ending))
  T.eq(#joined, 1); T.eq(joined[1].opcode, ws.OP_TEXT); T.ok(joined[1].payload == data .. "b")

  local nested = ws.parser()
  T.eq(#assert(nested:feed(ws.encode(ws.OP_TEXT, "first", { mask = false, fin = false }))), 0)
  T.eq(#assert(nested:feed(other:sub(1, 17))), 0)
  local msg, err = nested:feed(other:sub(18))
  T.eq(msg, nil); T.eq(err, "new message inside fragmented one")

  -- A valid following frame that is over this parser's configured limit must
  -- still reject the whole feed, even after completing the previous frame.
  local limited = ws.parser({ max_message = #data })
  local too_large = ws.encode(ws.OP_TEXT, data .. "b", { mask = false })
  T.eq(#assert(limited:feed(other:sub(1, 17))), 0)
  local valid, failure = limited:feed(other:sub(18) .. too_large:sub(1, 4))
  T.eq(valid, nil); T.eq(failure, "frame too large")
  local later, sticky = limited:feed(other)
  T.eq(later, nil); T.eq(sticky, failure)
end)

T.test("final unmasked feed does not copy the whole payload twice", function()
  local data = string.rep(string.rep("abcdefghijklmnop", 256), 128)
  local wire = ws.encode(ws.OP_BINARY, data, { mask = false })
  local p, chunk = ws.parser(), 65536
  local before_last = (#wire - 1) // chunk * chunk
  for i = 1, before_last, chunk do
    T.eq(#assert(p:feed(wire:sub(i, i + chunk - 1))), 0)
  end
  local final = wire:sub(before_last + 1)
  local gc = collectgarbage
  local running = gc("isrunning")
  if running then gc("collect") end
  gc("stop")
  local ok, messages, kib = pcall(function()
    local before = gc("count")
    local messages = assert(p:feed(final))
    return messages, gc("count") - before
  end)
  gc(running and "restart" or "stop")
  T.ok(ok, tostring(messages))
  T.eq(#messages, 1); T.eq(messages[1].opcode, ws.OP_BINARY)
  T.ok(messages[1].payload == data, "chunked payload must round-trip")
  -- The unchanged bundled Lua copy+slice path uses about 1024 KiB here.
  -- Allow ample headroom above the one 512 KiB payload, but not a second copy.
  T.ok(kib < 768, ("final 512 KiB payload feed allocated %.0f KiB"):format(kib))
end)

T.test("real socket.lua receive(n) consumes partial on timeout", function()
  package.loaded["luna_core"] = nil
  local feeds = { "abc", "def" }
  package.preload["luna_core"] = function()
    return { gettime = os.time, sleep = function() end, monotonic = os.clock,
      tcp_recv = function() local d = table.remove(feeds, 1); if d then return d end; return nil, "timeout" end,
      select = function() return nil end }
  end
  local ok, real = pcall(dofile, dir .. "/../lua/socket.lua")
  assert(ok, real)
  local s = real.tcp(); s:setfd(1); s:settimeout(0)
  local d, e, part = s:receive(65536)
  T.eq(e, "timeout"); T.eq(part, "abcdef")
  local _, _, part2 = s:receive(65536)
  T.eq(part2, "", "partial not re-delivered")
end)

T.finish("cdp_wsframe")
