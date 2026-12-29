-- Test rig: four ships for the AI companions to lead, and raiders on a timer.
game.on("start", function()
  if store.done then return end
  store.done = true
  for _, class in ipairs({ "Lancer", "Kestrel", "Lancer", "Kestrel" }) do
    print("rig " .. class .. " " .. tostring(game.give_ship(class, "player")))
  end
end)
game.every(5, function()
  local t = game.time()
  store.next_wave = store.next_wave or 240
  if t < store.next_wave then return end
  store.next_wave = t + 300
  for i = 1, 4 do
    game.spawn_ship{ faction = "RedJackals", class = "Reaper", near = "player", free = true }
  end
end)
