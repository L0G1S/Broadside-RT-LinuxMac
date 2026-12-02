# Work plan: five performance problems (branch `perf/top-5-fixes`)

Measured on 2026-12-01 on the development laptop (Ryzen AI 9 365, Linux 7.3, Wine 11.22;
no card and no title started). The translator is timed by a harness kept outside the
tree: it calls `victory_shader::emit::translate` on every n-th container of a pipeline
book a run wrote and prints a digest of all outputs, which did not change. `perf` is
refused on this PC (#122), so profiles are gdb samples of a worker thread. The record is
in `docs/linux-proton.md`, "The translator's time and the heap under Wine".

## 1. Translation on many threads under Wine waits in the process heap: done, behind a switch
- Evidence: 1,600 containers on 16 threads take 3.03 s (48 s CPU) built for Linux and
  7.75 s (124 s CPU) as the Windows build under Wine. `precompile.rs:893` and the warm
  run this on every thread for the title's 25,985 programs.
- Fix: `VICTORY_HEAP=stripes` in `crates/victory-gpu/src/heap.rs`, off by default.
- Result: 6.18 and 6.47 s with the switch unset, 2.92 and 2.92 s with it. The heap's six
  tests pass under Wine both ways. Not run in the title or on Windows: #123.

## 2. The structure pass's table of results: done
- Evidence: 53 % of translation samples are in `structure_pass`; the slowest 5 % of
  containers take 71 % of the time.
- Planned: standard forms before the lookup, and the high branch's slot fetched ahead.
- Result: 3,000 containers on one thread, 28.8 s to 26.2 s. The forms gave 2 %; the
  fetch ahead gave nothing and is not in. Most of the gain was not in the plan: the
  table capped at 8 MiB where it was 32 (7 %). `victory-shader`'s 399 tests pass.

## 3. A table of the module's own for `Bools::mk`: tried, slower, not in
- Evidence: `mk`'s lookup 13.7 % by line, the hash map's search 19 % inclusive.
- Result: 30.85 s against 28.8 s. Most lookups make a new node, and for those the
  general map reads only its control bytes. Written up in #120.

## 4. A translation asks the allocator 51,884 times: done in part
- Result: 45,692 allocations and 9,912 reallocations a container (12 % and 7 % fewer)
  from four sites. The time is inside the noise natively; under Wine on 16 threads it
  is part of item 1's 7.1 s to 6.3 s. The larger sites are left: #124.

## 5. The Linux launcher's tests take seven minutes: not done
- Evidence: 239 tests in 417 s with 53 s of CPU; the watcher's fixed tick of 5 s
  (`scripts/play-proton.sh:1411`). Not begun; the evidence and a way are in #121.

## Seen and not taken: the frame rate in play under Proton
The largest problem a player has (7.7 fps at the median on the 8 GB laptop, runs 6 and 9)
is not in this list: a fix there counts only once it has run in the title on the card,
and this session started neither. What was measured without them (a write watch asking
under Wine costs by the size of the range and by busy threads; 113 us a kernel call in
run 6's log; 250 to 450 ms of every 5 s asking what of a texture's memory is mapped) is
in comments on #23 and #26.
