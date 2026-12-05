# Local gevent search experiment for #2971

On this generated catalog, the median authenticated missing-book GET during a broad search fell from **701.8 ms to 7.0 ms**. The following measurements used real HTTP over loopback to the production application entry point, `cps.py`, with its gevent listener. Each run booted a new server and generated its own SQLite files. The client ran in a separate process in the same network-isolated container.

| Measurement | Upstream route at 04e065dae | Worker enabled |
| --- | ---: | ---: |
| Idle missing-book GET, median of 10 | 3.8 ms | 4.0 ms |
| Missing-book GET during search, median of 10 | 701.8 ms | 7.0 ms |
| Range of those 10 overlap samples | 692.7–722.7 ms | 4.4–10.2 ms |
| Broad search, median of the same 10 | 848.4 ms | 773.7 ms |
| Missing-book GET during a six-search burst, one trial | 5,022.8 ms | 5.5 ms |
| Search responses in the burst | 6 × 200 | 4 × 200, 2 × 503 with Retry-After |

The overlap probe was issued 150 ms after submitting the broad search, following a warm-up. The request was `GET /api/v1/books?search=の&page=1&per_page=50`. A restricted reader searched and a separately authenticated admin requested a known-missing book. Both endpoints used the normal Flask login, visibility and serializer paths. There were 126,000 synthetic CJK titles, one shared author, one denied tag, one hidden book and one searchable comments column. Storage was local to Docker. A separate control run with the flag off on the experimental branch gave a 717.1 ms median overlap latency.

Both versions returned the same ordered first-page IDs and the same complete selection of 62,998 IDs for the restricted reader. The admin saw 63,000 matches. A custom-column-only search returned the expected single book, and selecting more than the supported limit returned HTTP 413. The 14 existing quick-search parity and cost tests also passed.

## Reproduce

Build a development image from this branch, then run the same benchmark with the worker off and on. These commands exercise the current trial defaults. The historical comparison above used the inline route at `04e065dae` and a four-slot worker with immediate rejection at capacity.

```sh
docker build -t cwng-search-dev .
docker run --rm --network none -v "$PWD:/src:ro" -w /src \
  --entrypoint python3 cwng-search-dev scripts/bench_catalog_search_worker.py
docker run --rm --network none -v "$PWD:/src:ro" -w /src -e CWNG_EXPERIMENTAL_SEARCH_WORKER=1 \
  --entrypoint python3 cwng-search-dev scripts/bench_catalog_search_worker.py
```

The final JSON line contains the ordered page IDs, the idle samples and all ten [search, overlap] pairs in milliseconds, plus burst outcomes. The benchmark creates temporary databases and uses the fixture accounts only inside its disposable container.

## Implementation and limits

The route resolves the user's filters and sort on the request greenlet. A single native worker evaluates the count and ordered ID selection and loads the selected rows and their sort values in one read transaction on a private SQLite connection with both real databases attached read-only. Reusing the default engine would share the serialized StaticPool connection with the request thread. The request greenlet checks current access and serializes the loaded page. An edit can leave an in-flight page on the previous snapshot, while a subsequent search picks up the edit. The feature is opt-in for gevent with local Linux file-backed SQLite, for regular pages of 1–500 items and the existing select-all path. Other platforms and network share mode use inline search.

After a worker read, the route reloads the reader's restrictions from app.db. This includes the settings copied onto Guest at the start of an anonymous request. A metadata commit triggers a worker-side check of the book IDs affected by the reader's language and tag rules. Configured restriction columns use the canonical visibility predicate. For Select all, a commit to either database during the scan triggers verification of the exact total and ordered selection on the worker. The route also rebuilds the reader’s filters and checks for further writes before releasing the result. If access changed or a selected book disappeared, the worker can repeat the selection once. Further changes or a replaced library return HTTP 503 with a one-second retry hint. The serving thread does no fallback count after a worker result.

With the worker enabled, serving and worker connections watch the resolved database paths through SQLite's attachment opens. This catches a temporary replacement even when the pathname returns to the original inode before the next stat. The serving connection publishes the verified paths and identities only after both attachments succeed. If a directory watch cannot start, the serving connection can still open and search inline. A local library replacement triggers a reconnect even if the copy tool preserves file size and timestamps. A failed reopen is retried on the next eligible request, including when the original file returns. Desktop connections open existing files only and wait for the replacement monitor to adopt a changed file. Search returns a retryable 503 when it detects an interrupted open.

Reopening under a different filename requires the relevant SQLite sidecars to be safely retired. In Desktop mode, even after a read-only connection closes, the old WAL can still contain committed pages. Reconnect waits in that state. Once SQLite has checkpointed the original catalog and the destination has settled, a subsequent request adopts it and reads the saved metadata. The health probe also waits for adoption because a read-only SQLite connection can create sidecars at the new filename. [SQLite's guidance on moving open databases](https://www.sqlite.org/howtocorrupt.html#unlinking_or_renaming_a_database_file_while_in_use)

The initial prototype admitted four requests including the active search. Beyond that it returned HTTP 503 with a one-second retry hint. The burst comparison includes this load shedding. The single-search comparison has no rejections.

The refreshed Python impact map reconciled the GET route to `list_books` and resolved its direct calls to `_catalog_book_query`, `_join_sort`, `_selection_response`, and `_rows_to_items` with high confidence. It reported 306 blind spots in the module, led by unknown receivers or attributes (224) and ambiguous attribute names (46), including ORM query chains. It excludes frontend and template consumers. Historical recall ranges from 12.5% on raw co-changes to 80% on curated module-level pairs. The HTTP measurements exercise paths the static map cannot resolve.

## Sustained searches with concurrent writes

`scripts/stress_catalog_search_worker.py` uses the same Docker image, fixture and gevent entry point as the original benchmark. Each container warms the catalog, then runs a 12-second control with writes and unrelated requests only, a minute of six simultaneous searches every six seconds, and a minute of two evenly spaced searches per second. Each phase also sends four authenticated unrelated GETs per second, two authenticated rating PUTs per second to the app, and two independent SQLite commits per second to a custom column in the library. The harness reads back the final rating and searches for the last committed custom-column value after each phase.

The load generator schedules arrivals against the clock regardless of how many searches are pending. It rotates through six pages, checks totals and ordered IDs for each successful search, and checks the response body and retry hint on every 503. It measures latency from the scheduled arrival and waits for outstanding work before changing phases. The unrelated GET targets a missing book by default. Set `STRESS_DETAIL_PROBE=1` to fetch and validate an existing book's full detail response. Set `STRESS_SECONDS` to change the length of both search phases.

```sh
docker run --rm --network none -v "$PWD:/src:ro" -w /src \
  -e CWNG_EXPERIMENTAL_SEARCH_WORKER=1 \
  -e CWNG_EXPERIMENTAL_SEARCH_THREADS=1 -e CWNG_EXPERIMENTAL_SEARCH_ADMISSION=8 \
  -e CWNG_EXPERIMENTAL_SEARCH_SINGLE_SCAN=1 \
  --entrypoint python3 cwng-search-dev scripts/stress_catalog_search_worker.py
```

The worker defaults off. When enabled, the trial defaults are one thread and eight admitted searches, including searches queued for the thread. A request that finds all slots occupied waits cooperatively for up to 250 ms. If no slot opens, it receives HTTP 503 with a one-second retry hint. The measurements below predate this grace period. With the single-scan flag, a default-sort page gets its IDs and exact total from one query using SQLite's window count over distinct visible books. An out-of-range page still computes its exact total. Other sorts and select-all use the original worker queries. Each request reads current database state and there is no cross-request cache.

### Results on the 126,000-book fixture

Each row below includes 240 unrelated GETs, 120 rating updates and 120 library updates. Every one completed with its expected result. The search latency column describes successful searches only. Drain time measures how long outstanding work continued past the scheduled end of the phase. Each configuration ran in its own container, sequentially, on a host with an eight-core Intel i7-9700K.

| Threads / admitted | Query | Search arrivals | Search 503s / sent | Search p95 (s) | GET p95 (ms) | Rating p95 (ms) | Library write p95 (ms) | Drain (s) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 4 | Two queries | Bursts | 20 / 60 | 3.33 | 49 | 79 | 32 | 0 |
| 1 / 8 | Two queries | Bursts | 0 / 60 | 4.97 | 37 | 75 | 35 | 0 |
| 2 / 8 | Two queries | Bursts | 6 / 60 | 9.09 | 45 | 71 | 22 | 2.64 |
| 1 / 8 | Single scan | Bursts | 0 / 60 | 2.76 | 52 | 72 | 36 | 0 |
| 1 / 4 | Two queries | 2/s | 44 / 120 | 3.29 | 30 | 29 | 22 | 2.23 |
| 1 / 8 | Two queries | 2/s | 40 / 120 | 6.49 | 28 | 29 | 23 | 5.03 |
| 2 / 8 | Two queries | 2/s | 62 / 120 | 9.74 | 55 | 56 | 22 | 7.52 |
| 1 / 8 | Single scan | 2/s | 0 / 120 | 0.51 | 45 | 64 | 28 | 0 |

With the single scan, the control phase without searches gave p95s of 49 ms for the unrelated GET, 51 ms for the rating PUT and 29 ms for the library update. Under bursts the slowest GET took 125 ms against 52 ms in the control. The wider queue absorbed short bursts, and using one scan brought the sustained service rate up to the offered two searches per second on this catalog.

A fresh container repeated the single-scan test with `STRESS_DETAIL_PROBE=1` and `STRESS_SECONDS=120`. The authenticated GET fetched the full detail for book 2 while that book's rating and library metadata were being updated.

| Phase | Searches completed / sent | Search p95 | Detail GET p95 / max | Rating p95 | Library write p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Control without searches | — | — | 65 / 184 ms | 64 ms | 27 ms |
| Bursts of six | 120 / 120 | 2.87 s | 67 / 308 ms | 76 ms | 37 ms |
| Two per second | 240 / 240 | 0.55 s | 64 / 183 ms | 49 ms | 26 ms |

All 960 detail GETs, 480 rating PUTs and 480 library commits during the two search phases succeeded. Both phases drained by their scheduled end. Burst traffic still increased tail latency, particularly for the slowest detail GET. This measures one broad term in the default sort, on warm local storage with small writes. Concurrent bulk imports, library replacement, network storage and sustained arrival rates above two searches per second remain unmeasured. The worker retains its admission bound to handle overload.

The refreshed impact map at `d17727182` connected the live catalog route to the worker via an exact Python import. It reported 19 unresolved or guessed calls in the worker module and 312 in the route module. In particular, it guessed file locks for gevent semaphore calls. The map covers Python only, with historical recall ranging from 12.5% to 80%. This experiment exercises the route through real HTTP.

### After the Guest and mixed-write review fixes

With visibility revalidation enabled, the same 126,000-book fixture served 60/60 searches in bursts of six and 120/120 searches at two per second. Each search phase ran for 60 seconds with one worker, eight admission slots, single-scan search and the full book-detail probe. Search p95 was 3.39 s in bursts and 506 ms at two per second. Detail GET p95 was 59 ms in the 12-second control, 58 ms during bursts and 42 ms at two per second. The slowest detail GET took 196, 199 and 197 ms respectively. All 480 detail GETs, 240 rating updates and 240 library writes in the search phases succeeded.

The impact map at the review head traced the catalog route to the worker. It classified 35 calls in the worker module as unresolved or guessed, including gevent semaphore and thread-pool calls. The request tests check the serving thread directly and exercise Guest access changes during response construction.

The follow-up review at `18a344215` exercised three cases that failed on that commit: a tag removed during Select all, a changed read status in app.db, and a replacement library with unchanged size and modification time. The regressions also cover revocation of personal library membership, a hidden-book row retained in the ORM session, a second write during verification, and replacement during response construction.

The refreshed map reconciled the route to `list_books`, resolved its worker call by exact import, and resolved the worker’s version check as a local symbol. It reported 48 blind spots in the worker, 354 in the route module and 610 in the database module, mostly unknown receivers (32, 262 and 515). For example, the map guessed the target of `_pool.apply` at worker line 180. It covers Python only, with historical recall of 12.5–80%. File-backed request and reconnect tests exercise those runtime paths.

On the final revision, a live HTTP Select all started with 62,998 matches. A separate app.db writer hid the first book while the request was outstanding. The response and a subsequent request both contained exactly the 62,997 remaining IDs in order. The mixed-write workload completed 180/180 paginated searches, 480 detail GETs, 240 rating updates and 240 library writes. Detail GET p95 was 65 ms in the control, 66 ms during bursts and 43 ms at two searches per second. Search p95 was 3.35 s in bursts and 0.98 s at two per second. One sustained search completed 0.28 s after the phase ended. Local test runs overlapped this workload.

### Commit timing and SQLite sidecars

The freshness check reads both SQLite data versions on a dedicated read-only connection, outside a transaction, through response construction. This sees commits made through the serving connection. A regression stages a deletion on that connection, allows verification to read the previous committed snapshot, then commits or rolls back. Only the commit removes the ID from the response.

Replacement tests leave committed frames in the original write-ahead log (WAL), keep a read transaction open, and stage a writer while the WAL is empty. Reconnect uses SQLite on the displaced library handle to obtain exclusive access and checkpoint the old WAL. It defers adoption if another connection still owns the database, a rollback journal is active, or it cannot identify the sidecars. A separate test removes the new file during setup and returns it afterwards. The next eligible check opens it and reads the replacement title. An orphaned nonempty sidecar of unknown origin can still require a coherent restore.

At `3dc0f8d20` the static impact map reconciled the catalog GET to the handler and resolved the handler-to-worker call and worker-to-version check exactly. It recorded 62 worker, 354 route-module and 609 database-module blind spots, primarily unknown receivers. Its guess for the native pool call at worker line 187 required direct inspection. Coverage stops at Python, and historical recall ranges from 12.5% to 80%.
