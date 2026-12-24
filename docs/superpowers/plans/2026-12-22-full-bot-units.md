# Full bot: the dispatch table of the build units

Every build unit of the subsystem designs DES-B1a to DES-B10 and of the outlined maps (O1 to O6, `docs/superpowers/specs/2026-12-22-full-bot-outline.md`; all under `docs/superpowers/specs/2026-12-22-full-bot-*.md`): 91 rows, ~7275k tokens of builder size. A unit's own section in the build plan of its spec is its requirements; the rules all units share are in the run's `briefs/_build-rules.md`. This file is the only copy of the table that is kept up to date.

**State on 2026-12-24 (merge MERGE20; the whole suite at 1a6162d7: 9414 passed, 13 skipped, one of the 9414 only with the temp folder on C:).** In `p2-bot`: every row but the ones named here. *Not in `p2-bot` and with no branch named here:* B1b-U4, B1b-U5A, B1b-U5B. *Not built, dropping them is asked of Hong:* B7-E2, B9-T2, B9-T3. *Under way on `p2-runeedge`, no row:* RUNE-EDGE (a rune whose icon the minimap's edge cuts off is found too). *Built, but its proofs are not made yet:* B6b-4a and 4b (`focus_check`; `title` still needs a recording with a terminal in front). B9-T1's tool has not measured in the game yet. *Half done:* B4-U7, steps 0 to 6 and 8 of the flash session (results in `firmware/README.md`, "Board identity"); steps 7 to 7d (`focus_check`) wait for the next sitting with the game closed. *Units that came later and have no row:* APP-READY (a run names a floor that the map draws at another height than the minimap shows, before its first key), merged; the simple farming mode (H260: a map needs no farm file, one attack goes out after every teleport that moved her), merged; B4-U8 (the repair of keys that a broken Bluetooth link leaves down: `input/link_repair.py`, `route/session.py`), merged; B1b-U2a-4 to 6 (the finder's phantom of a closed window, and windows that open in a hole of the pictures; frozen and judged, finder 40679b2, ADJ301), merged. A run with nobody at the PC stays refused on every map until the bot test was seen on Hong's own game (H261).

**How to read it.** A unit may start when every unit under "Waits for" is merged. Rows are sorted by wave (the length of the longest chain before the unit), so building in row order never meets a missing piece. (Rows 36 and 45 kept their numbers when TEXT273 raised their waves to 5 and 6; every unit they wait for still stands above them. Row 37, B8-U6, was dropped by TEXT273b; the other rows keep their numbers. Row 3 is now rows 3 and 3b, for the two units of B1b U2a. Rows 85 to 91 came last and stand behind the last row of their wave.) **Units run side by side when neither waits for the other and they share no file:** any two ready units may run together unless one is in the other's "Not beside" cell (they share a source, test, data or config file). "notes only" = they share nothing but a `CLAUDE.md`; run them together only if the second to merge takes that file over. Units that need only `records.py` of B2a-E1 (B2a-E2, B6a-2, B9-L1) may start after E1's first commit. **B1b-U2a-1 is dispatched first** (B1b part 4, ruled: before every other unit of B1 to B9). Whichever of B2a-E1, B6a-1 and B8-U1 is built first makes the empty `farm/__init__.py` (identical files, so it does not count as shared below). The measurement runs M1 to M16 are steps, not units, except where a unit is one. Paths: `src/` is left out (`farm/` = `src/farm/`); `tests/`, `tools/`, `assets/`, `firmware/`, `docs/`, `data/`, `scripts/` are from the repo root.

| # | wave | Unit | Size | Waits for [gate outside the code] | Files | Not beside |
|---|---|---|---|---|---|---|
| 1 | 0 | B10-a | ~100k | nothing | classes/{moves,kanna_moves,table}.py controller/{map_format,controller}.py route/{params,terrain,route_graph,locate,planner,session}.py route/sim/{run,recovery,world,report}.py route_view/model.py gui/{gui,map_editor}.py tools/{route_tab_sim,route_dump}.py route/CLAUDE.md | -; notes only: B2a-E1, B4-U5 |
| 2 | 0 | B4-U1 | ~95k | nothing | input/protocol.py input/harness/vk_codes.py firmware/{protocol.h,Helix_BLE.ino,test} tests/input/{test_protocol,test_link,test_listener,test_vk_codes,test_firmware_constants}.py tests/CLAUDE.md CLAUDE.md | -; notes only: B10-c1, B7-A2b |
| 3 | 0 | B1b-U2a-1 | ~60k | nothing | screen/{__init__,types,windows}.py assets/hud/lie_detector_title.png tests/screen/{test_windows,window_pictures}.py | - |
| 4 | 0 | B5a-U1 | ~65k | nothing | rune_solver/{solve,attempt_log,trip}.py rune_solver/CLAUDE.md | -; notes only: B5a-U2, B5b-V1, B5a-U3, B2b-F1 |
| 5 | 0 | B5a-U2 | ~70k | nothing | assets/rune rune_solver/spawn.py rune_solver/harness/{rune_icon,eval_spawn}.py rune_solver/CLAUDE.md | -; notes only: B5a-U1, B5b-V1, B5a-U4a, B5a-U4b, B2b-F1 |
| 6 | 0 | B5b-V1 | ~45k | nothing | rune_solver/{policy,rune_book}.py rune_solver/CLAUDE.md | -; notes only: B5a-U1, B5a-U2, B5a-U3, B5a-U4a, B5a-U4b, B5a-U5, B5a-U6a, B5a-U6b, B5a-U7a |
| 7 | 0 | B2a-E1 | ~75k | nothing | route/{walker,leg_log}.py route/CLAUDE.md tests/route/{test_walker_hooks,test_between_legs}.py farm/{__init__,records}.py tests/farm/test_records.py | -; notes only: B10-a, B4-U5, B10-c1, B10-c2 |
| 8 | 0 | B6a-1 | ~80k | nothing | farm/needs_look.py | - |
| 9 | 0 | B8-U1 | ~60k | nothing | farm/plan.py tests/farm/test_plan.py | - |
| 85 | 0 | O1 | ~100k | nothing | controller/outline.py tests/controller/test_outline.py tests/fixtures/wild_pig_land_{outline.csv,outline.ropes.json,ground.json} | - |
| 86 | 0 | O3 | ~85k | nothing | controller/outline_heights.py tests/controller/test_outline_heights.py tests/fixtures/{ff2_minimap.png,wpl_minimap.png,wild_pig_land_reads.json} (and O1's three fixtures, identical files) | - |
| 3b | 1 | B1b-U2a-2 | ~105k | B1b-U2a-1 | screen/windows.py tests/screen/{test_windows,window_pictures}.py | - |
| 10 | 1 | B10-b | ~105k | B10-a | route/side_rule.py route/{route_graph,planner,params,route_preview}.py pyproject.toml | B1a-U1, B3-U2 |
| 11 | 1 | B4-U2 | ~60k | B4-U1 | input/link.py tests/input/test_link.py tests/route/test_session.py | B2b-F1 |
| 12 | 1 | B4-U3 | ~50k | B4-U1 | firmware/{Helix_BLE.ino,pair_board.py,README.md} firmware/CLAUDE.md tests/input/test_firmware_identity.py | - |
| 13 | 1 | B4-U4 | ~75k | B4-U1 | input/{actions,input_layer}.py input/CLAUDE.md tests/input/{test_actions,test_input_layer}.py | - |
| 14 | 1 | B4-U5 | ~65k | B4-U1 | route/sim/link.py tests/route/test_sim_link.py route/CLAUDE.md | -; notes only: B10-a, B2a-E1, B10-c1, B10-c2, O2 |
| 15 | 1 | B4-U6 | ~100k | B4-U1 | input/harness/{listener,probe,faults}.py tests/input/{test_listener,test_probe,test_faults}.py | - |
| 16 | 1 | B3-U1 | ~50k | B10-a | classes/{kit,kanna_kit,table}.py tests/classes/test_kit.py | - |
| 17 | 1 | B1a-U1 | ~100k | B1b-U2a-1 [may start at U2a-1's first commit, which holds the three type files, without waiting for the merge (B1a part 4). Ledger 2026-12-22: B1a-U1's builder makes those three files itself, as its own first commit. If B1a-U1 makes them, B1b-U2a-1 starts from that commit, so nobody writes them twice] | screen/types.py vision/{vision,minimap_follow}.py main.py route/runtime.py pyproject.toml | B10-b, B10-c1, B3-U2 |
| 18 | 1 | B5a-U3 | ~60k | B5a-U2 | rune_solver/{watch,run}.py rune_solver/CLAUDE.md | B5a-U4b, B2b-F1; notes only: B5a-U1, B5b-V1, B5a-U4a |
| 19 | 1 | B5a-U4a | ~85k | B5a-U1 | rune_solver/{trip,runtime}.py rune_solver/CLAUDE.md | -; notes only: B5a-U2, B5b-V1, B5a-U3, B2b-F1 |
| 20 | 1 | B8-U3 | ~75k | B8-U1, B10-a | farm/{map_draft,plan_score}.py | - |
| 21 | 2 | B10-c1 | ~60k | B10-b | route/leg_check.py route/session.py gui/route_tab.py pyproject.toml CLAUDE.md route/CLAUDE.md | B1a-U1, B3-U2; notes only: B4-U1, B2a-E1, B4-U5, B3-U3 |
| 22 | 2 | B3-U2 | ~90k | B3-U1, B4-U1 | profile/{__init__,profile,active_kit}.py pyproject.toml .gitignore tests/profile/{test_profile_file,test_active_kit,made_up_kits}.py | B10-b, B1a-U1, B10-c1, O2 |
| 23 | 2 | B1a-U2 | ~85k | B1a-U1 | screen/{layout,glyphs,bars,exp}.py assets/hud tests/screen/data | - |
| 24 | 2 | B5a-U4b | ~90k | B5a-U4a | rune_solver/{trip,rune_params,run}.py rune_solver/CLAUDE.md | B5a-U3, B2b-F1; notes only: B5a-U2, B5b-V1 |
| 25 | 3 | B10-c2 | ~95k | B10-c1 | route/harness/measure_moves.py route/sim/{report,run}.py route/route_preview.py route_view/model.py gui/map_editor.py route/CLAUDE.md gui/CLAUDE.md route_view/CLAUDE.md | O2; notes only: B2a-E1, B4-U5 |
| 26 | 3 | B3-U3 | ~65k | B3-U2 | profile/quickslots.py tools/read_keys.py assets/skill_icons/kanna tests/profile/test_quickslots.py profile/CLAUDE.md CLAUDE.md | -; notes only: B10-c1, B7-A2b, B6b-5, O4a |
| 27 | 3 | B1a-U3 | ~85k | B1a-U1, B1a-U2 | screen/{watch,windows}.py | - |
| 28 | 3 | B5a-U5 | ~95k | B5a-U4b, B5a-U3 | rune_solver/{hooks,solve,detector,trip,run}.py tests/rune_solver/rune_fakes.py rune_solver/CLAUDE.md | B2b-F1; notes only: B5b-V1 |
| 29 | 3 | B2b-F1 | ~100k | B2a-E1, B4-U1, B4-U4, B10-c1, B5b-V1 | route/session.py rune_solver/{run,hooks}.py tests/route/test_session.py rune_solver/CLAUDE.md | B4-U2, B5a-U3, B5a-U4b, B5a-U5, B5a-U6a, B7-A1, B5a-U6b, B5a-U7a, B5a-U7b, O6; notes only: B5a-U1, B5a-U2, B5a-U4a, B5b-V2, B5b-V3 |
| 30 | 3 | B8-U2 | ~80k | B8-U1, B3-U2, B10-c1 | farm/plan.py tests/farm/test_validate_farm.py | - |
| 31 | 4 | B1a-U4 | ~80k | B1a-U3 | screen/record.py | - |
| 32 | 4 | B1b-U1 | ~50k | B1a-U3 | screen/{title,layout}.py assets/hud tests/screen/test_title.py | - |
| 33 | 4 | B5a-U6a | ~80k | B5a-U5 | rune_solver/{solve,trip,rune_params,run}.py rune_solver/CLAUDE.md | B2b-F1; notes only: B5b-V1 |
| 34 | 4 | B6a-2 | ~95k | B6a-1, B2a-E1, B2b-F1, B1a-U1 | farm/{safety,run_end,farm_log}.py watch/watcher.py | B9-L1 |
| 35 | 4 | B7-A1 | ~85k | B10-c1, B10-c2 | gui/{messages,run_texts,route_tab}.py route/session.py | B2b-F1, B8-U5, O2 |
| 38 | 4 | B9-L1 | ~105k | B2a-E1, B1a-U2, B2b-F1 | farm/{farm_log,summary}.py farm/measure/report.py farm/CLAUDE.md | B6a-2 |
| 87 | 4 | O2 | ~115k | O1, B10-c1, B2b-F1 | controller/{controller,node,map_format}.py route/{session,outline_notes}.py route/sim/run.py route_view/{model,window}.py pyproject.toml tests/controller/{test_outline_load,test_map_format}.py tests/route/{test_outline_notes,test_session_outline,test_sim_run}.py tests/route_view/{test_view_model,test_view_window}.py controller/CLAUDE.md route/CLAUDE.md route_view/CLAUDE.md | B3-U2, B7-A1, B10-c2; notes only: B4-U5 |
| 36 | 5 | B8-U4 | ~90k | B8-U2, B8-U3, B3-U2, B1a-U4, B6a-1 | tools/map_setup.py tests/tools/test_map_setup.py tests/fixtures/wild_boar_land.* tests/fixtures/drafts/{two_gaps,weak}.draft.json | - |
| 39 | 5 | B1a-U5 | ~100k | B1a-U4 [PC with the game visible; M4 part b needs Hong (H104)] | farm/measure/record_game.py tools/{screen_cost,key_timing_check}.py vision/CLAUDE.md screen/CLAUDE.md | - |
| 40 | 5 | B1b-U2b | ~70k | B1b-U2a-2, B1b-U1, B1a-U4 | screen/{windows,watch}.py tests/screen/{test_windows,test_windows_watch}.py | - |
| 41 | 5 | B5a-U6b | ~95k | B5a-U6a, B5a-U2 | rune_solver/{trip,rune_params,run}.py tests/rune_solver/rune_fakes.py rune_solver/CLAUDE.md | B2b-F1; notes only: B5b-V1 |
| 42 | 5 | B6a-3 | ~75k | B6a-2, B1a-U3 | farm/safety.py | - |
| 43 | 5 | B6a-4 | ~70k | B6a-2, B1a-U3 | farm/run_end.py | - |
| 44 | 5 | B7-A2a | ~70k | B7-A1 | gui/{gui,route_tab,messages}.py | - |
| 46 | 5 | B9-L2 | ~70k | B9-L1 | farm/measure/compare.py farm/CLAUDE.md | -; notes only: B9-T1, B9-T2, B9-T3 |
| 88 | 5 | O4a | ~110k | O2, B10-c2 | gui/{map_editor,outline_panel}.py controller/{map_csv,map_format}.py tests/controller/{test_map_editor_outline,test_map_csv_characterization,test_map_format}.py gui/CLAUDE.md controller/CLAUDE.md CLAUDE.md | -; notes only: B7-A2b, B3-U3, B6b-5 |
| 89 | 5 | O5 | ~40k | O2, B8-U2 | farm/plan.py tests/farm/{test_plan,test_validate_farm}.py docs/superpowers/specs/2026-12-22-full-bot-{b7-app,b8-maps}.md | - |
| 91 | 5 | O6 | ~40k | O2, B7-A1 | route/{session,outline_notes}.py gui/run_texts.py tests/route/{test_outline_notes,test_session_outline}.py (and B7-A1's test of run_texts) | B2b-F1, B7-A2b, B7-A3, B7-A4, B8-U5 |
| 45 | 6 | B8-U4b | ~60k | B8-U4 [none: the pictures exist, see B8 §4] | tests/fixtures/wild_boar_land.* data/farm/drafts maps | - |
| 47 | 6 | B1b-U3 | ~70k | B1b-U2b, B1a-U4 | screen/{known_windows,windows}.py assets/hud tests/screen/test_known_windows.py | - |
| 48 | 6 | B5a-U7a | ~95k | B5a-U6b | rune_solver/{saved_frames,trip,rune_params,solve,run}.py rune_solver/harness/eval_outcome.py rune_solver/CLAUDE.md | B2b-F1; notes only: B5b-V1 |
| 49 | 6 | B2a-E2 | ~70k | B2a-E1, B6a-3, B5b-V1, B8-U1, B3-U2, B1a-U2 | farm/{status,choose,cooldowns,pace,drinks,exp_clock}.py tests/farm/fakes.py | - |
| 50 | 6 | B2b-F5 | ~95k | B2a-E1, B1a-U4, B3-U2, B4-U1, B4-U4, B4-U5, B6a-1, B6a-2, B6a-3, B8-U1 | farm/sim/{clock,link,world,watches}.py | - |
| 51 | 6 | B6a-5a | ~80k | B6a-3, B6a-4, B1a-U4 | farm/measure/false_alarms.py | - |
| 52 | 6 | B6b-1 | ~80k | B6a-1, B6a-2, B6a-3, B4-U1 | farm/human_input.py | - |
| 53 | 6 | B6b-2 | ~90k | B6a-1, B6a-2, B6a-3, B1a-U3, B4-U4 | farm/focus.py | - |
| 54 | 6 | B7-A2b | ~100k | B7-A2a | gui/{gui,setup_rows,route_tab,live_minimap,minimap_lost,run_texts}.py tools/route_tab_sim.py gui/CLAUDE.md CLAUDE.md | B8-U5, O6; notes only: B4-U1, B3-U3, B6b-5, O4a, O4b |
| 90 | 6 | O4b | ~90k | O4a, O3, O5 | gui/{map_editor,outline_panel}.py controller/{map_csv,map_format}.py tests/controller/{test_map_editor_heights,test_map_format}.py gui/CLAUDE.md | -; notes only: B7-A2b |
| 55 | 7 | B1b-U4 | ~80k | B1a-U4, B1b-U2b, B1b-U3, B1a-U5 [needs a recording of B1a-U5] | screen/record.py screen/CLAUDE.md tests/screen/test_keep.py | - |
| 56 | 7 | B5a-U7b | ~95k | B5a-U7a, B5b-V1 | rune_solver/{solve,trip,run,watch}.py rune_solver/harness/blind_labels.py tests/rune_solver/rune_fakes.py rune_solver/CLAUDE.md | B2b-F1, B5b-V2, B5b-V3, B5b-V4 |
| 57 | 7 | B5b-V2 | ~90k | B5b-V1, B5a-U7a | rune_solver/{trip,rotation}.py rune_solver/CLAUDE.md | B5a-U7b; notes only: B2b-F1 |
| 58 | 7 | B2a-E3 | ~105k | B2a-E2, B4-U4, B1a-U3 | farm/engine.py tests/farm/fakes.py | - |
| 59 | 7 | B2b-F2 | ~50k | B2a-E2 | pyproject.toml farm/extras.py tests/test_farm_import_lists.py | - |
| 60 | 7 | B6a-5b | ~50k | B6a-5a [its cases pass only with B1b-U2b] | farm/measure/{covered_window,false_alarms}.py | - |
| 61 | 7 | B6b-3 | ~105k | B6b-1, B6b-2, B6a-4, B2b-F1, B8-U1, B8-U2, B3-U2, B10-a, B10-c1 | farm/start.py | - |
| 62 | 8 | B5b-V3 | ~70k | B5b-V2 | rune_solver/trip.py rune_solver/CLAUDE.md | B5a-U7b; notes only: B2b-F1 |
| 63 | 8 | B2a-E4 | ~95k | B2a-E3, B5a-U4a | farm/engine.py tests/farm/fakes.py | - |
| 64 | 8 | B6b-4a | ~95k | B6b-3, B1b-U2b | farm/measure/focus_check.py | - |
| 65 | 8 | B6b-5 | ~55k | B6b-3, B6a-5a, B6a-5b | farm/measure/preflight.py docs/superpowers/in-game-session.md CLAUDE.md | -; notes only: B3-U3, B7-A2b, O4a |
| 66 | 8 | B1b-U5A | ~35k | B1a-U5, B1b-U2b, B1b-U3, B6a-5a, B6a-5b [65 min standing recording, no key] | data/farm/pictures (no source file) | - |
| 67 | 9 | B4-U7 | ~60k | B4-U2, B4-U3, B4-U4, B4-U5, B4-U6, B6b-4a [Hong's word; one merge check first; with M1 (Hong, 30 s)] | (live, no code) | - |
| 68 | 9 | B2b-F3 | ~95k | B2b-F1, B2b-F2, B2a-E4, B1a-U4, B5b-V1, B6a-1, B6a-2, B6a-3, B6a-4, B6b-1, B6b-2, B6b-3, B8-U1, B8-U2 | farm/{extras,records}.py tests/farm/fakes.py | - |
| 69 | 9 | B6b-4b | ~35k | B6b-4a, B6a-5a | farm/measure/focus_check.py | - |
| 70 | 10 | B2b-F4 | ~75k | B2b-F3, B3-U2, B8-U1, B8-U2 | farm/{session,run}.py | - |
| 71 | 11 | B5b-V4 | ~95k | B5b-V3, B2b-F4 | rune_solver/{run,runtime,watch}.py farm/session.py rune_solver/CLAUDE.md | B5a-U7b |
| 72 | 11 | B2b-F6 | ~105k | B2a-E4, B2b-F4, B2b-F5, B8-U4, B9-L1 | farm/sim/{rune,script,run,judge}.py | - |
| 73 | 11 | B7-A3 | ~105k | B7-A2b, B2b-F4, B3-U2, B8-U1 | gui/{route_tab,setup_rows,run_texts,profiles,farm_panel}.py pyproject.toml | B8-U5, O6 |
| 74 | 12 | B5b-V5 | ~80k | B5b-V4, B2a-E4, B2b-F6, B5a-U7b | tests/rune_solver (joined run) | - |
| 75 | 12 | B6a-6 | ~95k | B6a-4, B2b-F6, B6b-1, B6b-2, B6b-3 | tests/farm/test_run_ends.py | - |
| 76 | 12 | B7-A4 | ~85k | B7-A3, B6a-1 | gui/{farm_panel,route_tab,run_texts}.py tools/route_tab_sim.py | B8-U5, O6 |
| 77 | 12 | B7-E1 | ~110k | B7-A3, B3-U2 [phase 2] | gui/{profile_editor,setup_rows}.py | B7-E2 |
| 78 | 12 | B7-E2 | ~140k | B7-A3, B8-U2, B8-U3 [phase 2; split in two] | gui/{farm_editor,setup_rows}.py | B7-E1 |
| 79 | 12 | B8-U5 | ~30k | B6b-3, B2b-F6 | farm/start.py gui/run_texts.py | B7-A1, B7-A2b, B7-A3, B7-A4, O6 |
| 80 | 12 | B9-T1 | ~110k | B9-L1, B2b-F4, B2b-F5, B2b-F6 | farm/measure/{toolkit,cli,locks}.py farm/CLAUDE.md | -; notes only: B9-L2 |
| 81 | 13 | B7-A5 | ~45k | B7-A4, B2b-F5, B2b-F6 | tools/route_tab_sim.py | - |
| 82 | 13 | B9-T2 | ~80k | B9-T1, B10-c2 | farm/measure/moves.py route/harness/measure_moves.py farm/CLAUDE.md | -; notes only: B9-L2, B9-T3 |
| 83 | 13 | B9-T3 | ~90k | B9-T1, B1a-U4 | farm/measure/{reach,lasting}.py farm/CLAUDE.md | -; notes only: B9-L2, B9-T2 |
| 84 | 14 | B1b-U5B | ~35k | B1b-U5A, B2b-F4, B6b-4a, B6b-4b, B6b-5, B4-U7, B8-U4b, B3-U3, B9-T1, B9-T3 [bot runs in the game, H169 and H187; M1, M2, M4 passed] | data/farm/pictures scripts/full-bot (no source file) | - |
