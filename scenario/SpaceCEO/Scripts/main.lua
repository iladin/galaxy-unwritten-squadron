-- Space CEO: the CEO is ODILE, an AI. She runs 41 ships and an empire that grows on their profits, so that the player can play.
-- Nothing here waits for the player. Everything that has to survive a save is in `store` (its keys are texts: it is kept as JSON).

local US = "Meridian"                       -- the game's id of the power that became the Forty-Two Group (factions.json)
local RIVALS = { "Orion", "Caldera", "Helion", "Varda" }
local NAMES = { Orion = "the Orion Free Worlds", Caldera = "the Caldera Syndicate",
  Helion = "the Helion Concord", Varda = "the Varda Dominion" }

-- the 41: { hull, how many, job }
local ROSTER = {
  { "HelionSunbreaker", 2, "ready" }, { "Lancer", 5, "guard" }, { "HelionFlarestrike", 1, "guard" }, { "Kestrel", 1, "pip" },
  { "Aurora", 6, "trade" }, { "Mule", 4, "trade" }, { "HelionDawnrunner", 4, "trade" },
  { "Termite", 4, "mine" }, { "HelionAstrolabe", 2, "mine" }, { "HelionRayharvest", 2, "mine" },
  { "HelionSunskipper", 3, "contract" }, { "HelionDawnlance", 2, "contract" },
  { "MuleC", 3, "build" }, { "HelionBrightspear", 2, "bounty" },
}
local HIRES = { { "Mule", "trade" }, { "Termite", "mine" }, { "Aurora", "trade" }, { "HelionDawnrunner", "trade" }, { "HelionAstrolabe", "mine" } }
local MOST_SHIPS = 80                       -- the company stops buying ships here, for the frame rate's sake

-- what the empire's warships cost the company: { hull, how many, credits for the lot }
local SQUADRONS = { { "Raptor", 4, 600000 }, { "HelionSunbreaker", 2, 1500000 }, { "HelionFlarestrike", 2, 2500000 }, { "Trident", 1, 4000000 } }
local START, RESERVE = 25000000, 5000000    -- what the account opens with, and the working capital the traders keep
local KEEP = 0.4                            -- the share of everything ever earned that stays in the player's account
local WAR_FROM, PEACE = 600, 240            -- seconds: the first war, the pause between two
local TAKE = 60                             -- pressure that wins a sector

local function minutes(n) return n * 60 end
local function money(n)
  if math.abs(n) >= 1e6 then return ("%.1f M"):format(n / 1e6) end
  return ("%d k"):format(math.floor(n / 1000))
end
local function say(text) game.comms{ name = "ODILE", faction = US, role = "dispatch", female = true, stance = "friendly", text = text } end
local function pip_says(text) game.comms{ name = "Pip", faction = US, role = "pilot", stance = "friendly", text = text } end
local function news(text) store.news = text; game.message(text, "log") end

-- the company ---------------------------------------------------------------------------------------------------------

local function fleet()
  local by = {}
  for _, s in ipairs(game.fleet()) do by[tostring(s.id)] = s end
  return by
end

local function put_to_work(id, job)
  local me = game.ship()
  if job == "trade" or job == "mine" then return game.order(id, job) end
  if (job == "guard" or job == "pip") and me then return game.order{ ship = id, kind = "protect", target = me.id } end
  if job == "ready" then return game.order(id, "hold") end        -- free for a Squadron pilot, who flies the game's own missions with them
  return true
end

local function hire(class, job)
  local id, why = game.give_ship(class, store.office or "player")
  if not id then id, why = game.give_ship(class) end
  if not id then return nil, why end
  store.jobs[tostring(id)] = job
  if job == "pip" then store.pip = id end
  put_to_work(id, job)
  return id
end

-- A ship whose standing order got lost goes back to its work. Contract and builder ships have theirs below.
local function keep_working(ships)
  local gone, me = {}, game.ship()
  for id, job in pairs(store.jobs) do
    local s = ships[id]
    if not s then gone[#gone + 1] = id
    elseif not s.flown and not s.busy and (s.order == "none" or s.order == "hold") and job ~= "contract" and job ~= "build" and job ~= "bounty" and job ~= "ready" then
      put_to_work(s.id, job)
    elseif (job == "guard" or job == "pip") and me and store.guarding ~= me.id then put_to_work(s.id, job) end
  end
  if me then store.guarding = me.id end
  for _, id in ipairs(gone) do                 -- lost: insurance buys the same job again, a little later
    local job = store.jobs[id]
    store.jobs[id] = nil
    store.lost = store.lost + 1
    if job ~= "pip" then store.replace[#store.replace + 1] = job end
  end
end

local HULL_FOR = { guard = "Lancer", trade = "Mule", mine = "Termite", contract = "HelionSunskipper", build = "MuleC", bounty = "HelionBrightspear", ready = "HelionSunbreaker" }

-- sectors -------------------------------------------------------------------------------------------------------------

local function look_at_galaxy()
  local owned, of, all, free = {}, {}, 0, {}
  for id = 0, 400 do
    local s = game.sector(id)
    if not s then if id > store.last_sector then break end
    else
      all = all + 1
      store.last_sector = math.max(store.last_sector, id)
      if s.owner == US then owned[#owned + 1] = s
      elseif s.owner then of[s.owner] = of[s.owner] or {}; table.insert(of[s.owner], s)
      else free[#free + 1] = s end
    end
  end
  store.owned, store.all = #owned, all
  return owned, of, free
end

local function stations()                       -- Outposts to fly contracts to; looked up once a load, in slices
  local list, from = {}, 0
  return function()
    if from < 4000 then
      for id = from, from + 399 do
        local s = game.station(id)
        if s and s.alive then
          if s.kind == "Outpost" and s.sector == store.home and not store.office then store.office = id end
          if s.kind == "Outpost" or s.kind == "TradeStation" then list[#list + 1] = id end
        end
      end
      from = from + 400
    end
    return list
  end
end
local ports = stations()

-- contracts: a fast ship flies to a station somewhere and is paid when it lands ------------------------------------------

local function contracts(ships)
  local list = ports()
  if #list == 0 then return end
  for id, job in pairs(store.jobs) do
    local s = job == "contract" and ships[id]
    if s and not s.flown then
      local c = store.contracts[id]
      if c and (s.sector == c.sector and not s.busy) then
        game.give_credits(c.pay)
        store.done_contracts = store.done_contracts + 1
        store.contracts[id] = nil
        news(("Contract done: %s delivered to %s for %s Cr."):format(s.name, c.name, money(c.pay)))
      elseif c and not s.busy and (c.tries or 0) < 5 then       -- it had not left the last dock yet and dropped the order
        c.tries = (c.tries or 0) + 1
        -- a ship may keep dropping it while it sits in the dock; an order to fly to the sector gets it out
        if not game.order{ ship = s.id, kind = "move", sector = c.sector, x = 0, y = 0 } then game.order{ ship = s.id, kind = "dock", station = c.station } end
      elseif not c or not s.busy or game.time() > c.till then
        local to                                       -- the one of four that is nearest to the middle of the map
        for _ = 1, 4 do
          local t = game.station(list[math.random(#list)])
          if t and t.alive and t.sector ~= s.sector and (not to or t.sector < to.sector) then to = t end
        end
        if to and to.owner ~= store.war and
           (game.standing(to.owner or US) or 0) > -10 and game.order{ ship = s.id, kind = "dock", station = to.id } then
          store.contracts[id] = { station = to.id, sector = to.sector, name = to.name, pay = 60000 + math.random(0, 12) * 10000, till = game.time() + minutes(90) }
        end
      end
    end
  end
end

-- bounties: two corvettes hunt pirates that turn up in a sector of the empire, and are paid when the last one is down. The far
-- fights are the game's own. (Rust's idea: missions that do themselves.) ----------------------------------------------------

local function bounties(ships, owned)
  local crew = {}
  for id, job in pairs(store.jobs) do if job == "bounty" and ships[id] and not ships[id].flown then crew[#crew + 1] = ships[id] end end
  local b = store.bounty
  if b then
    if b.left <= 0 then
      game.give_credits(b.pay)
      store.done_bounties = store.done_bounties + 1
      store.bounty = nil
      news(("Bounty paid: %s Cr for clearing %s."):format(money(b.pay), b.name))
    elseif game.time() > b.till then store.bounty = nil
    else
      for _, s in ipairs(crew) do
        if not s.busy then
          if s.sector ~= b.sector then game.order{ ship = s.id, kind = "move", sector = b.sector, x = b.x, y = b.y }
          else for foe in pairs(b.foes) do if game.order{ ship = s.id, kind = "attack", target = tonumber(foe) } then break end end end
        end
      end
    end
    return
  end
  for _, s in ipairs(crew) do                      -- between two bounties they watch the home sector
    if not s.busy and s.order ~= "patrol" then game.order{ ship = s.id, kind = "patrol", sector = store.home } end
  end
  if #crew == 0 or #owned == 0 or game.time() < store.next_bounty then return end
  local o = owned[math.random(#owned)]
  b = { sector = o.id, name = o.name, x = math.random(-25, 25), y = math.random(-25, 25), foes = {}, left = 0, till = game.time() + minutes(30), pay = 150000 + 10000 * math.random(0, 15) }
  for i = 1, 2 do
    local id = game.spawn_ship{ faction = "Ashen", class = "Reaper", sector = o.id, x = b.x + i, y = b.y }
    if id then b.foes[tostring(id)] = true; b.left = b.left + 1 end
  end
  store.next_bounty = game.time() + minutes(6)
  if b.left > 0 then store.bounty = b end
end

-- the builders: one flies to a sector, works there for a minute, and opens a branch office. In space that nobody holds
-- that also makes the sector the empire's; everywhere it raises what the sector pays ---------------------------------------

local function branches(ships, owned, free)
  local taken, sites = {}, {}
  for _, b in pairs(store.building) do taken[tostring(b.sector)] = true end
  local function add(list)
    for _, o in ipairs(list) do
      local k = tostring(o.id)
      if not store.offices[k] and not taken[k] then sites[#sites + 1] = o return end
    end
  end
  for id, job in pairs(store.jobs) do
    local s = job == "build" and ships[id]
    if s and not s.flown then
      local b = store.building[id]
      if b then
        if s.sector == b.sector and not s.busy then
          b.left = b.left - 1
          if b.left <= 0 then
            local here = game.sector(b.sector)
            store.building[id] = nil
            store.offices[tostring(b.sector)] = true
            if here and not here.owner and game.set_owner(b.sector, US) then
              store.settled = store.settled + 1
              game.message(("%s is ours: the first branch office is open."):format(b.name), "mission")
            else news(("The branch office in %s is open."):format(b.name)) end
          end
        elseif not s.busy and not game.order{ ship = s.id, kind = "move", sector = b.sector, x = 0, y = 0 } then store.building[id] = nil end
      else
        sites = {}
        store.turn = (store.turn or 0) + 1
        if store.turn % 3 == 0 then add(owned) add(free) else add(free) add(owned) end     -- two in three go out to new space
        for _, o in ipairs(sites) do
          if game.order{ ship = s.id, kind = "move", sector = o.id, x = 0, y = 0 } then
            store.building[id] = { sector = o.id, name = o.name, left = 6 }
            taken[tostring(o.id)] = true
            break
          end
        end
      end
    end
  end
end

-- the money: what the empire pays its pilot, and what ODILE does with the profit -------------------------------------

local function dividend(owned)
  local offices = 0
  for _, o in ipairs(owned) do if store.offices[tostring(o.id)] then offices = offices + 1 end end
  store.open = offices
  store.dividend = 30000 + 8000 * #owned + 12000 * offices           -- a minute
  game.give_credits(store.dividend)
end

local function spend(cost)
  local have = game.credits()
  if have - cost < RESERVE + KEEP * math.max(0, have + store.spent - START) then return false end
  game.give_credits(-cost)
  store.spent = store.spent + cost
  return true
end

local function invest(ships)
  local count = 0
  for _ in pairs(ships) do count = count + 1 end
  store.ships = count
  if #store.replace > 0 then
    local job = table.remove(store.replace, 1)
    hire(HULL_FOR[job], job)
  end
  if store.grow and count < MOST_SHIPS and game.time() > store.next_hire then
    local h = HIRES[store.hired % #HIRES + 1]
    local row = game.table("ships", h[1])
    if spend(row and row.price or 3000000) and hire(h[1], h[2]) then
      store.hired = store.hired + 1
      store.next_hire = game.time() + 300
      news(("ODILE bought a %s. It is already at work."):format(h[1]))
    end
  end
end

-- the empire's wars. While a war lasts the game gives a sector back to whoever has the Outpost there, so what the fleet wins is
-- occupied first. It changes hands when the other side signs, and stays, because from then on there is peace -------------------

local function press(sector, by)
  local k = tostring(sector)
  store.pressure[k] = (store.pressure[k] or 0) + by
end

local function front(of)                          -- the enemy sector under the most pressure
  local best, most
  for _, s in ipairs(of[store.war] or {}) do
    local p = store.pressure[tostring(s.id)] or 0
    if store.goal[tostring(s.id)] and not store.occupied[tostring(s.id)] and (not most or p > most) then best, most = s, p end
  end
  return best
end

local function reinforce(target)
  for n = 0, #SQUADRONS - 1 do                     -- the next kind in turn that the company can pay
    local q = SQUADRONS[(store.sent + n) % #SQUADRONS + 1]
    if spend(q[3]) then
      local made = 0
      for i = 1, q[2] do
        if game.spawn_ship{ faction = US, class = q[1], sector = target.id, x = math.random(-20, 20), y = math.random(-20, 20) } then made = made + 1 end
      end
      store.sent = store.sent + n + 1
      press(target.id, 5 + q[3] / 200000 * made / q[2])
      return
    end
  end
end

local function sign_over(rival)
  store.signed[rival] = true
  store.war = nil
  store.pressure, store.occupied, store.holding = {}, {}, 0
  store.next_war = game.time() + PEACE
  store.signed_count = (store.signed_count or 0) + 1
  game.make_peace(US, rival)
  game.change_standing(rival, 30)
  game.message(("%s has signed. It keeps its capital and works for the Forty-Two Group now."):format(NAMES[rival]:gsub("^t", "T")), "mission")
  say(("%s just signed the contract. They keep their capital, we keep everything else. No need to land for the ceremony."):format(NAMES[rival]:gsub("^t", "T")))
end

local function wage_war(owned, of)
  if not store.fight then return end
  if not store.war then
    if game.time() < store.next_war then return end
    local pick, fewest
    for _, r in ipairs(RIVALS) do
      local n = #(of[r] or {})
      if not store.signed[r] and (not fewest or n < fewest) then pick, fewest = r, n end
    end
    if not pick then return end
    local ok, why = game.declare_war(US, pick)
    store.war_why = why
    if ok or why then
      store.war, store.war_since, store.pressure, store.occupied, store.holding = pick, game.time(), {}, {}, 0
      store.goal = {}                              -- what it holds now is what we ask for; later gains of theirs come over with the rest
      for _, s in ipairs(of[pick] or {}) do if not s.capital then store.goal[tostring(s.id)] = true end end
      store.goals = #(of[pick] or {}) - 1
      say(("A business decision, pilot: we are taking over %s. The fleet is on its way, and you are not needed. Enjoy your flight."):format(NAMES[pick]))
    end
    return
  end
  local target = front(of)
  if not target then return sign_over(store.war) end     -- nothing left but the capital
  store.front, store.front_name = target.id, target.name
  press(target.id, 15)                                -- the war office keeps at it even when the till is empty
  reinforce(target)
  store.progress = math.min(TAKE, math.floor(store.pressure[tostring(target.id)] or 0))
  if store.progress >= TAKE then
    store.occupied[tostring(target.id)] = true
    store.holding = store.holding + 1
    game.message(("Our fleet holds %s."):format(target.name), "mission")
  end
end

local function collect(of)                         -- what the powers that signed still hold comes over, all but the capital
  for r in pairs(store.signed) do
    for _, s in ipairs(of[r] or {}) do
      if not s.capital and game.set_owner(s.id, US) then store.taken = store.taken + 1 end
    end
  end
end

-- Pip -------------------------------------------------------------------------------------------------------------------------

local TROUBLE = {
  "Hey, small problem. I followed a very friendly signal and it was not friendly. Could someone come and get me?",
  "So, hypothetically, if a pilot told some pirates that their ship looked cheap, how fast could you get here?",
  "I have them surrounded. They are on every side of me. Help would be nice.",
  "My engine is making the noise again. Also there are pirates. Mostly there are pirates.",
  "I was only looking at the wreck. Nobody said the wreck had friends!",
}
local THANKS = { "You came yourself! I will tell everyone. Sorry about the paint.", "You flew out here for me. I owe you lunch. Again." }
local SENT = { "The guards got me out. Tell ODILE thanks. Same time next week?", "Safe! The guards are very good. Very tired of me, but good." }

local function trouble()
  local me = game.ship()
  if store.rescue or not me or me.docked_at then return end
  local s = store.pip and fleet()[tostring(store.pip)]
  if not s then hire("Kestrel", "pip"); store.next_trouble = game.time() + 120; return end
  if s.sector ~= me.sector then game.order{ ship = s.id, kind = "protect", target = me.id }; store.next_trouble = game.time() + 60; return end
  local a = math.random() * 2 * math.pi
  local x, y = math.floor(18 * math.cos(a)), math.floor(18 * math.sin(a))
  local r = { x = x, y = y, sector = me.sector, foes = {}, left = 0, at = game.time(), n = store.rescued + 1 }
  game.order{ ship = s.id, kind = "move", sector = me.sector, x = x, y = y }
  for i = 1, 3 do
    local id = game.spawn_ship{ faction = "Ashen", class = i == 1 and "Corsair" or "Reaper", sector = me.sector, x = x + i, y = y + 2, name = "Debt collector" }
    if id then r.foes[tostring(id)] = true; r.left = r.left + 1 end
  end
  if r.left == 0 then store.next_trouble = game.time() + 120; return end
  store.rescue = r
  pip_says(TROUBLE[(r.n - 1) % #TROUBLE + 1])
end

local open_rescue
function open_rescue()
  local r = store.rescue
  if not r then return end
  r.mission = game.mission{ id = "pip" .. r.n, title = "Rescue Pip", giver = US, start = true,
    text = "Pip is in trouble again. Fly there and help, or carry on: the guards go in a minute.",
    reward = { credits = 100000 },
    steps = { { ["goto"] = { sector = r.sector, x = r.x, y = r.y, reach = 6 }, text = "Fly to Pip, or let the guards handle it" },
              { task = "Drive off the pirates around Pip" } },
    on_step = function(e) if e.next == 2 and store.rescue then store.rescue.came = store.rescue.came or not store.rescue.over end end }
end

local function end_rescue()
  local r = store.rescue
  r.over = true
  store.rescued = store.rescued + 1
  if r.came then store.in_person = store.in_person + 1; game.give_credits(250000) end
  local list = r.came and THANKS or SENT
  pip_says(list[r.n % #list + 1])
  for _, m in ipairs(game.missions()) do                -- both steps count as done, whoever did them
    if m.script_id == "pip" .. r.n then for _ = m.step, m.steps do game.mission_step(m.id) end end
  end
  store.rescue = nil
  store.next_trouble = game.time() + minutes(math.random(12, 18))
  for id, job in pairs(store.jobs) do if job == "guard" or job == "pip" then put_to_work(tonumber(id), job) end end
end

local function rescue_goes_on(ships)
  local r = store.rescue
  if not r then if game.time() > store.next_trouble then trouble(); open_rescue() end return end
  local age = game.time() - r.at
  if r.left <= 0 or age > minutes(8) then return end_rescue() end
  if age > 60 and game.time() > (r.again or 0) then              -- the guards go, and again every half minute
    if not r.sent then say("Never mind, pilot. I have sent the guards to fetch Pip.") end
    r.sent, r.again = true, game.time() + 30
    for id, job in pairs(store.jobs) do
      if job == "guard" and ships[id] and not ships[id].flown then
        for foe in pairs(r.foes) do if game.order{ ship = tonumber(id), kind = "attack", target = tonumber(foe) } then break end end
      end
    end
  end
end

-- what ODILE reports ----------------------------------------------------------------------------------------------------------------------

local function line()
  if store.ended then return "The galaxy is under contract." end
  if store.rescue then return "Pip needs rescuing (again)" end
  if store.war then return ("%s: %d of %d sectors held"):format(NAMES[store.war]:gsub("^the ", ""), store.holding or 0, math.max(store.holding or 0, store.goals or 1)) end
  if not store.fight then return "No takeovers, at your request" end
  return "Preparing the next takeover"
end

local function show()
  local f = game.finances(1)
  store.hour = f.income - f.expenses
  local set = { money = { text = money(game.credits()) .. " Cr" }, empire = { value = store.owned, max = store.all, trail = store.owned .. " / " .. store.all },
    powers = { text = ("Powers signed: %d of %d"):format(store.signed_count or 0, #RIVALS) }, now = { text = line() } }
  if not game.panel_set("ceo", set) then
    game.panel{ id = "ceo", title = "Forty-Two Group", anchor = "top_right", x = 24, y = 370, width = 250, content = {
      { type = "text", id = "money", text = set.money.text, size = "large" },
      { type = "bar", id = "empire", text = "Sectors", trail = set.empire.trail, value = store.owned, max = math.max(1, store.all) },
      { type = "text", id = "powers", text = set.powers.text }, { type = "text", id = "now", text = set.now.text, color = "gold" } } }
  end
  game.ai_note{ key = "company", text = ("ODILE, an AI, is the CEO of the Forty-Two Group and runs it alone; the player is its free pilot and manages nothing. %d ships, %s Cr, %d of %d sectors, %d of 4 powers signed. Now: %s. Pip rescued %d times.")
    :format(store.ships or 42, money(game.credits()), store.owned, store.all, store.signed_count or 0, line(), store.rescued) }
end

local function report()
  local f = game.finances(6)
  local jobs = {}
  for _, j in pairs(store.jobs) do jobs[j] = (jobs[j] or 0) + 1 end
  game.window{ id = "desk", title = "ODILE's report", width = 620, content = {
    { type = "text", text = line(), size = "large" },
    { type = "text", text = ("Last %d hours: %s Cr in, %s Cr out. The empire pays us %s Cr a minute."):format(f.hours, money(f.income), money(f.expenses), money(store.dividend or 0)) },
    { type = "text", text = ("%d traders, %d miners, %d on contracts (%d done), %d on bounties (%d done), %d builders (%d branch offices), %d guards, %d ready for missions."):format(
      jobs.trade or 0, jobs.mine or 0, jobs.contract or 0, store.done_contracts, jobs.bounty or 0, store.done_bounties, jobs.build or 0, store.open or 0, jobs.guard or 0, jobs.ready or 0) },
    { type = "text", text = ("Sectors settled: %d, signed over to us: %d. Pip rescued %d times, %d of them by you."):format(store.settled, store.taken, store.rescued, store.in_person) },
    { type = "separator" },
    { type = "toggle", id = "fight", text = "ODILE may take over the other powers", value = store.fight },
    { type = "toggle", id = "grow", text = "ODILE may buy more ships with the profit", value = store.grow },
    { type = "row", items = { { type = "button", id = "close", text = "Back to flying", style = "primary" } } } },
    on_action = function(ev)
      if ev.id == "fight" or ev.id == "grow" then store[ev.id] = ev.value
      else game.window_close("desk") end
    end }
end

-- the clock -----------------------------------------------------------------------------------------------------------------------

game.on("start", function()
  local s = game.sector("head_office") or game.sector()
  if not store.jobs then
    for k, v in pairs{ jobs = {}, replace = {}, contracts = {}, building = {}, offices = {}, pressure = {}, signed = {}, lost = 0, hired = 0, sent = 0, spent = 0,
      taken = 0, rescued = 0, in_person = 0, done_contracts = 0, done_bounties = 0, next_bounty = 240, settled = 0, occupied = {}, holding = 0, owned = 1, all = 1, last_sector = 0, next_war = WAR_FROM, next_hire = 900, next_trouble = 300,
      fight = true, grow = true, home = s.id, queue = {} } do store[k] = v end
    for _, r in ipairs(ROSTER) do for _ = 1, r[2] do table.insert(store.queue, { r[1], r[3] }) end end
    say("Good morning, pilot. I am ODILE, the CEO. I have 41 ships, a plan for the galaxy, and no work for you at all. Go and fly. Control and E shows you how we are doing.")
  end
  game.hotkey{ key = "Ctrl+E", id = "desk", text = "ODILE's report", on_press = report }
  game.station_entry{ id = "desk", text = "ODILE's report", on_open = report }
  open_rescue()
end)

game.every(2, function()                              -- the 41 arrive a few at a time
  for _ = 1, 4 do
    local q = store.queue and store.queue[1]
    if not q then return end
    local id, why = hire(q[1], q[2])
    if not id then store.queue_why = why return end
    table.remove(store.queue, 1)
  end
end)

local function foe_down(ev)
  local r = store.rescue
  if r and r.foes[tostring(ev.ship)] then r.foes[tostring(ev.ship)] = nil; r.left = r.left - 1 end
  local b = store.bounty
  if b and b.foes[tostring(ev.ship)] then b.foes[tostring(ev.ship)] = nil; b.left = b.left - 1 end
  if store.war and ev.owner == store.war and ev.killer == US then press(ev.sector, 3); store.kills = (store.kills or 0) + 1 end
end
game.on("ship_destroyed", foe_down)
game.on("far_ship_destroyed", foe_down)
game.on("peace", function(ev)                         -- the diplomats made peace too early: ODILE does not agree
  if store.war and (ev.a == US or ev.b == US) and (ev.a == store.war or ev.b == store.war) then game.declare_war(US, store.war) end
end)
game.on("war_declared", function(ev)                   -- a power that has signed stays signed
  local other = ev.a == US and ev.b or ev.b == US and ev.a
  if other and store.signed[other] then game.make_peace(US, other) end
end)

game.every(5, function() if #store.queue == 0 then rescue_goes_on(fleet()) end show() end)
game.every(10, function()
  if #store.queue > 0 then return end
  local ships = fleet()
  contracts(ships)
  local owned, _, free = look_at_galaxy()
  branches(ships, owned, free)
  bounties(ships, owned)
end)
game.every(60, function()
  if #store.queue > 0 then return end
  local ships = fleet()
  keep_working(ships)
  local owned, of = look_at_galaxy()
  dividend(owned)
  invest(ships)
  wage_war(owned, of)
  collect(of)
  store.powers = {}
  for f, list in pairs(of) do store.powers[f] = #list end
  if not store.ended and (store.signed_count or 0) >= #RIVALS then
    store.ended = true
    game.victory(("Every great power has signed with the Forty-Two Group. %d sectors, %d ships, and Pip rescued %d times. ODILE thanks you for staying out of the way.")
      :format(store.owned, store.ships or 42, store.rescued))
  end
end)
