# ntdll: replacing a placeholder with a view of a committed section opens the placeholder before the file is mapped

Draft, not sent. It would go to Wine's bug tracker (Bugzilla, product Wine,
component ntdll; the merge requests and issues of gitlab.winehq.org/wine/wine
are the other place). Nobody has signed in anywhere or posted anything for it.
The search for an earlier report is in section "What was searched" at the end.

## What happens

When a placeholder is replaced by a view of a section that is committed whole
(`NtMapViewOfSectionEx` with `MEM_REPLACE_PLACEHOLDER`, as `MapViewOfFile3`
calls it), ntdll's unix side does it in two system calls. First `map_view`
gives the placeholder's own anonymous memory the view's protection with
`mprotect` (through `set_vprot`), then `map_file_into_view` puts the file over
it with `mmap(MAP_FIXED | MAP_SHARED)`. Between the two calls the address is
neither a placeholder nor the view. It is private, zero-filled memory that
any thread can read and write without a fault. A thread that touches it reads
zeros, and what it writes is thrown away when the file is mapped over it. No
fault and no error. Wine's own queries do not see the state,
because both calls are made under `virtual_mutex`; another thread's plain
load or store does.

On Windows the address is a placeholder until the view is there, and an access
to a placeholder faults (see "What is expected": this is from the documentation,
not from a run).

## Versions

Seen running:

- Wine 10.0 from Ubuntu 26.04's archive (10.0~repack-12ubuntu1), in a
  container with no display and a new prefix. `replace.c` below was not run
  here. A longer program of ours with the same replace step (not included; it
  adds a counting thread and counts) failed 3 of 3 runs of 20,000 rounds: the
  reader saw memory that was not the section's constant in 8,881 to 9,768 spans
  of reads, every read that was not the constant being zero, and the counting
  thread lost 3.0 to 3.6 million writes of 63 to 71 million.
- Wine 11.22 Staging, on a laptop, no display, a prefix of its own:
  `replace.c` below, three runs (numbers further down). It was also run twice
  in another prefix by a second person's check, on the same Wine 11.22
  Staging, with 14.3 and 13.7 million reads that were not the constant of
  about 300 million, all zero.
- Proton Experimental 11.0 (11.0-20261123b): `replace.c` was not run. One
  test of an application's own memory code, which rests on the same behaviour,
  failed 6 of 6 starts there.

Read in source, not run: `dlls/ntdll/unix/virtual.c` of Wine 10.0, of 11.22,
and of master (the mirror's head on 2026-12-01; the copy read earlier is
identical), and of Valve's branches `experimental_11.0`, `bleeding-edge` and
`proton_11.0`. The same two steps are in all of them. `set_vprot`,
`map_file_into_view` and `free_pages_preserve_placeholder` are the same text
in 11.22 and in Valve's tree (compared with diff).

## Reproducer

`replace.c` is a plain Windows program and holds nothing of an application.
A pagefile section is committed whole (`PAGE_READWRITE`, no `SEC_RESERVE`). A
view of it is made at a placeholder, then unmapped back to a placeholder
(`UnmapViewOfFile2` with `MEM_PRESERVE_PLACEHOLDER`) and mapped again at the
same address 20,000 times. A second thread reads one word of the view that
nobody ever writes after the setup. A vectored handler makes a read that
faulted again, so every read that returns must have returned the constant:
either the section's word or a fault. A read that returns anything else saw
memory that is not the section.

Built on Linux with clang-cl, against the Windows SDK and CRT headers and
libraries that `xwin` fetches (`$X` is its folder):

```
clang-cl --target=x86_64-pc-windows-msvc -O1 -fuse-ld=lld-link \
  /imsvc $X/crt/include /imsvc $X/sdk/include/ucrt /imsvc $X/sdk/include/um \
  /imsvc $X/sdk/include/shared replace.c /Fe:replace.exe \
  /link /libpath:$X/crt/lib/x86_64 /libpath:$X/sdk/lib/um/x86_64 \
  /libpath:$X/sdk/lib/ucrt/x86_64 kernel32.lib
```

Run with `WINEDEBUG=-all wine replace.exe`, no display. The source below is
the file as it was built and run.

```c
/* A view of a pagefile section is unmapped to a placeholder and mapped again
 * at the same address, 20000 times.  A second thread reads a word of the
 * view that never changes; a read that faults because the view is away is
 * made again by a vectored handler.  The address shows the section or a
 * placeholder and nothing else, so every read that returns must return the
 * constant.  Prints how many did not. */
#include <windows.h>
#include <stdio.h>

#define SIZE     (4 * 65536)
#define CONSTANT 0x1122334455667788ull

typedef PVOID (WINAPI *alloc2_fn)(HANDLE, PVOID, SIZE_T, ULONG, ULONG, void *, ULONG);
typedef PVOID (WINAPI *map3_fn)(HANDLE, HANDLE, PVOID, ULONG64, SIZE_T, ULONG, ULONG, void *, ULONG);
typedef BOOL (WINAPI *unmap2_fn)(HANDLE, PVOID, ULONG);

static volatile ULONG64 *base;
static volatile LONG stop;
static volatile ULONG64 reads;
static ULONG64 wrong, wrong_not_zero;

static LONG CALLBACK on_fault(EXCEPTION_POINTERS *info)
{
    EXCEPTION_RECORD *r = info->ExceptionRecord;
    if (r->ExceptionCode == EXCEPTION_ACCESS_VIOLATION && r->NumberParameters >= 2 &&
        r->ExceptionInformation[1] - (ULONG_PTR)base < SIZE)
        return EXCEPTION_CONTINUE_EXECUTION;
    return EXCEPTION_CONTINUE_SEARCH;
}

static DWORD WINAPI reader(void *arg)
{
    while (!stop)
    {
        ULONG64 v = base[0];
        if (v != CONSTANT) { wrong++; if (v) wrong_not_zero++; }
        reads++;
    }
    return 0;
}

int main(void)
{
    HMODULE kb = GetModuleHandleW(L"kernelbase.dll");
    alloc2_fn alloc2 = (alloc2_fn)GetProcAddress(kb, "VirtualAlloc2");
    map3_fn map3 = (map3_fn)GetProcAddress(kb, "MapViewOfFile3");
    unmap2_fn unmap2 = (unmap2_fn)GetProcAddress(kb, "UnmapViewOfFile2");
    HANDLE section, thread;
    int i;

    section = CreateFileMappingW(INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, 0, SIZE, NULL);
    base = alloc2(GetCurrentProcess(), NULL, SIZE, MEM_RESERVE | MEM_RESERVE_PLACEHOLDER, PAGE_NOACCESS, NULL, 0);
    if (!section || !base ||
        map3(section, GetCurrentProcess(), (void *)base, 0, SIZE, MEM_REPLACE_PLACEHOLDER, PAGE_READWRITE, NULL, 0) != base)
    {
        printf("setup failed: error %lu\n", GetLastError());
        return 2;
    }
    base[0] = CONSTANT;
    AddVectoredExceptionHandler(1, on_fault);
    thread = CreateThread(NULL, 0, reader, NULL, 0, NULL);

    for (i = 0; i < 20000; i++)
    {
        ULONG64 r = reads;
        while (reads - r < 64) YieldProcessor();   /* the reader is using the view */
        if (!unmap2(GetCurrentProcess(), (void *)base, MEM_PRESERVE_PLACEHOLDER) ||
            map3(section, GetCurrentProcess(), (void *)base, 0, SIZE, MEM_REPLACE_PLACEHOLDER, PAGE_READWRITE, NULL, 0) != base)
        {
            printf("round %d failed: error %lu\n", i, GetLastError());
            return 2;
        }
    }
    stop = 1;
    WaitForSingleObject(thread, INFINITE);
    printf("%llu reads, %llu of them not the constant (%llu of those not zero)\n", reads, wrong, wrong_not_zero);
    printf("%s\n", wrong ? "FAILED: the address showed memory that is not the section" : "ok");
    return wrong != 0;
}
```

What it printed, Wine 11.22 Staging, three runs in a row:

```
238326929 reads, 10936792 of them not the constant (0 of those not zero)
FAILED: the address showed memory that is not the section
264226277 reads, 11292507 of them not the constant (0 of those not zero)
FAILED: the address showed memory that is not the section
268827058 reads, 12884232 of them not the constant (0 of those not zero)
FAILED: the address showed memory that is not the section
```

The text "0 of those not zero" is the program's count of reads that were neither
the constant nor zero: every wrong read was a zero. A read that faulted is
made again by the handler and is not counted; the count is of reads that
returned.

Controls, all on Wine 11.22 Staging:

- The same program with one of Wine's two steps left out (the shim below):
  3 of 3 runs `ok`, 212 to 241 million reads, none wrong.
- A longer program of ours with the same replace step, with a section made
  `SEC_RESERVE` and committed after each map, so that the first step has no
  access to give (see below): 0 wrong in 3 runs of 20,000 rounds on 11.22,
  and 0 in 3 runs on 10.0. The same program with a committed section: wrong
  in every run.
- In the application whose test fails, the same change made for real: its
  sections made `SEC_RESERVE` and committed whole once. Its test of a thread
  using a page while the neighbours are mapped again failed 50 of 50 on 11.22
  Staging and 6 of 6 under Proton Experimental 11.0 without the change, and
  passed 250 of 250 and 30 of 30 with it. (That costs the application a
  server request at each query or protection change of such a view, which is
  why it is not a fix for it.)
- A read of the same word that is made once, at a moment of its own and not
  made again: of 20,000 rounds, 4,364 to 5,922 faulted and 811 to 1,009 read
  zero without a fault, on 11.22. About one access in six or seven that does
  not meet the view meets zero-filled memory and no fault.

How long the window is: a shim under ntdll's unix side (below) timed the
calls on 11.22, in six runs of the application test. The address was away,
faulting, for 20 to 24 microseconds on average; then open for 2.1 to 2.7
microseconds on average, mostly 1 to 4,
between the end of the `mprotect` and the return of the `mmap`; 27 to 43
nanoseconds between the two calls. With the machine loaded, spans of zero
reads up to 0.07 to 0.44 ms were seen in the longer program, and 1.2 ms in an
earlier run whose output was not kept; the mapping thread losing its
processor inside the window would explain a long one, which was not shown.

## What is expected

By Windows' documented behaviour for placeholders, an address that is a
placeholder cannot be read or written, and `MEM_REPLACE_PLACEHOLDER` turns it
into the view in one step, so an access either faults or sees the view. There
is no third state. Nobody here has run `replace.c` or anything else on
Windows. This is the documentation's reading, and the draft does not claim a
Windows result.

## Where in Wine's source

`dlls/ntdll/unix/virtual.c`, in 11.22 (10.0 and Valve's branches differ in
line numbers only):

- `map_view`, the branch for `alloc_type & MEM_REPLACE_PLACEHOLDER`: sets
  `view->protect = vprot | VPROT_PLACEHOLDER` and calls
  `set_vprot( view, base, size, vprot )` (line 2026 in 11.22, 2023 in 10.0).
  `set_vprot` ends in `mprotect_range`, i.e. `mprotect`.
- `virtual_map_section` then calls `map_file_into_view` (line 3323 in 11.22,
  3250 in 10.0), which calls `mmap( host_addr, host_size, prot, flags, fd,
  offset )` with `MAP_FIXED` and `MAP_SHARED` for a writable view (line 2128
  in 11.22, 2117 in 10.0), replacing the memory.
- Master's `map_view` branch does `if (vprot & VPROT_COMMITTED) { ...
  set_vprot( view, base, size, vprot ); }` (line 2117): still the same first
  step for a committed view. For a view that is not committed (`SEC_RESERVE`),
  `get_unix_prot` gives `PROT_NONE`, so the first step opens nothing, and the
  window is not seen (the control above).
- In Valve's tree the same calls are at 2506 and 3805 (`experimental_11.0`,
  same file as `bleeding-edge`) and 2530 and 3829 (`proton_11.0`).

The unmap side is one call, `anon_mmap_fixed( .., PROT_NONE )`, with nothing
between.

## The direction of a fix

For a file mapping, set the page protections in Wine's own table
(`pages_vprot`) without the `mprotect`, and let the `mmap` of the file give
the access, so that the address goes from no access to the view in one call.
This is a direction, not a patch: no change to Wine's source was made or
built.

What tried it from outside is a preloaded shim (`LD_PRELOAD`, C, 236
lines, a measuring tool and not a patch). It watches three calls of ntdll's
unix side on addresses that held a writable shared view: the `mmap(PROT_NONE)`
that makes the placeholder, the `mprotect(read-write)` on that range, and the
file `mmap`. With its one switch on it leaves out the `mprotect` when the
file `mmap` is the same thread's next call (the `mmap` gives the access
itself), and makes it late, as Wine asked, if anything else follows. On
11.22 Staging with that one change:

- `replace.c`: 3 of 3 `ok`.
- The longer program: 3 of 3 runs with 0 wrong reads and 0 lost writes.
- The test of an application's memory code that fails every time without the
  shim (it failed 6 of 6 and 30 of 30 on 11.22): 100 of 100 passed, 1,200
  replacements a run, none made late. With the shim only logging, the same
  test failed 6 of 6.

It was run over about 132,000 replacements in that test and 140,000 in the
small programs. Whether other callers of `map_view` that rely on the
`mprotect` (write watches, executable views, a view of an image) need it was
not looked at.

## What was not run

- Anything on Windows.
- `replace.c` on Wine 10.0, on vanilla Wine (11.22 here is Staging), on
  master, and under Proton. Master and Valve's branches were read, not run.
- The shim under Proton.
- A change to Wine's source, built.
- Wine's own tests for placeholders against the shim.

## What was searched

Before this was written, an earlier report of the same behaviour was looked
for, and none was found. Wine's GitLab and Bugzilla themselves (web pages
and the public search interfaces) answer a script with a bot check, and the
check was not worked around, so they were not searched directly. What was
searched instead:

- the list archives at list.winehq.org that carry every Bugzilla change
  (wine-bugs), every merge request and its comments (wine-gitlab), the
  commits (wine-commits) and wine-devel, for `MEM_REPLACE_PLACEHOLDER`,
  `MapViewOfFile3`, `NtMapViewOfSectionEx`, `MEM_RESERVE_PLACEHOLDER`,
  `VirtualAlloc2`, `map_file_into_view`, `set_vprot`, "placeholder race" and
  "placeholder zero";
- the commit messages on the GitHub mirror of Wine for the same words, and the
  245 commits that touched `dlls/ntdll/unix/virtual.c` since April 2023;
- issues of Valve's Proton and wine repositories and of wine-staging;
- web search with several wordings of the symptom.

The reports and merge requests found on the same call are about other
things: bug 59603 (the replace is charged to commit space), bug 56161 and
merge request 4822 (alignment, with the test that followed it), bug 56122
(the same alignment, in an application), bug 56479 (an application that
fails to start; the thread does not say why) and merge request 2856 (which
added `MEM_REPLACE_PLACEHOLDER` to `map_view`). None mentions a read of zeros,
a second thread, or the order of `mprotect` and `mmap`. A search of titles and
bodies in an archive is not a reading of every comment, and the comments of
merge request 2856 were not read one by one.
