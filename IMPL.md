# IMPL: #680 Today on the phone wall (branch fix/today-served-680, PR #681)

#656 done: #660, #662, #676 merged; app installed 12-02 (1ab4612). Follow-ups #672, #678.

## Done
- Today's view-only buttons via viewButton() (data-phone); Answer stays el(); Today
  pill alone in the phone header; Agents/Today tabs at phone width; 44 px on touch;
  Show runs moves only on touch. Review r1-r4 fixed, each mutation-checked.
- r5 reader (head 4c4201f): wall 31/31 and rooms 104/104 green; stopped at the usage
  limit before its mutants and the phone suite finished.

## Next
- Fresh Opus r5 reader on 4c4201f (phone suite should be 89/5 as main: #490 #266 #578).
- Fix the #676 test flake: the Unpin focus check clicks a river that may be pinned
  already (unpins it, .x null); click only if aria-pressed is not true.
- CI green, merge #681; build-windows.sh (touch src-tauri/*/src/*.rs first), stop exe,
  installer /S, start; live 1920 shot of Today from :8318; shots README; fleet done.
