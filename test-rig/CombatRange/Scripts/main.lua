-- Helpers for the test that drives this rig from outside (gu_modder play lua).
kills = {}
game.on("ship_destroyed", function(ev)
  kills[#kills + 1] = ev.ship .. "|" .. ev.class .. "|" .. ev.owner .. "|" .. tostring(ev.killer) .. "|" .. tostring(ev.by_player)
end)

orders = {}      -- what the raiders were told, and the game's answer

-- One line a ship: id, class, owner, sector, x, y, z, hull, shield, doing, the order of an own ship
function ships()
  local orders, rows = {}, {}
  for _, s in ipairs(game.fleet()) do orders[s.id] = s.order end
  for _, s in ipairs(game.find_ships{ unseen = true, limit = 100 }) do
    local i = game.ship_info(s.id)
    if i then
      rows[#rows + 1] = table.concat({ i.id, i.class, i.owner, i.sector, i.x or 0, i.y or 0, i.z or 0, i.hull, i.shield,
        tostring(i.doing), tostring(orders[i.id]) }, "|")
    end
  end
  return table.concat(rows, ";")
end

function told(what)
  local ok, why = game.order(what)
  return ok and "accepted" or tostring(why)
end

-- Raiders a few kilometres off, one behind the other, sent after one ship
function raiders(class, count, target)
  local me, ids = game.ship_info("player"), {}
  for i = 1, count do
    local id, why = game.spawn_ship{ faction = "RedJackals", class = class, sector = me.sector, x = me.x + 4 + 2 * i, y = me.y, z = me.z, name = "Raider " .. i }
    ids[i] = id or 0
    orders[#orders + 1] = id and told{ ship = id, kind = "attack", target = target } or tostring(why)
  end
  return table.concat(ids, ",")
end
