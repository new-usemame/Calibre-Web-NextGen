-- Transport contract tests supply a synchronous fake server. The worker's
-- real scheduling and error paths are covered by network_worker_test.lua.
package.loaded.cwng_network_worker = {
    start = function(fn) return fn end,
    await = function(fn) return fn() end,
}
