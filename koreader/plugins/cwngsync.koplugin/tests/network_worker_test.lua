package.path = "../?.lua;" .. package.path
local has_ffi,ffi=pcall(require,"ffi")
local fixture
local function processIdentity() return ffi.C.getpid() end
local function waitForWorker() ffi.C.usleep(120000) end
if not has_ffi then
    fixture = dofile("fixtures/scheduled_worker.lua")
    processIdentity = function() return fixture.in_child and 1 or 0 end
    waitForWorker = function() end
end
if has_ffi then
ffi.cdef[[int fork(void); void _exit(int); int waitpid(int,int*,int); int usleep(unsigned int);]]
end
local queue,holds={},0
local ui={scheduleIn=function(_,_,fn) queue[#queue+1]=fn end,preventStandby=function() holds=holds+1 end,allowStandby=function() holds=holds-1 end}
if has_ffi then
package.loaded['ui/uimanager']=ui
package.loaded['ffi/util']={runInSubProcess=function(fn)
 local pid=ffi.C.fork(); assert(pid>=0)
 if pid==0 then local ok=pcall(fn); ffi.C._exit(ok and 0 or 1) end
 return pid end,isSubProcessDone=function(pid)return ffi.C.waitpid(pid,nil,1)==pid end}
else
    ui = package.loaded['ui/uimanager']
end
package.loaded.logger={warn=function(...) error('unexpected warning') end}
package.loaded.gettext=function(v)return v end
package.loaded.socketutil={set_timeout=function()end,reset_timeout=function()end}
local function run_until(check)
 if fixture then return fixture.runUntil(check) end
 for i=1,300 do if check() then return end; local fn=table.remove(queue,1);if fn then fn() end;ffi.C.usleep(2000) end
 error('timed out')
end
local client=require('CWNGSyncClient')
if has_ffi then ffi.cdef'int getpid(void);' end
local pid=processIdentity()
local function standbyHolds() return fixture and fixture.holds or holds end
local stub={reset_middlewares=function()end,enable=function()end}
local function slow()assert(processIdentity()~=pid);waitForWorker()end
function stub:update_progress(a) slow();return {status=200,body={percent=a.percentage}} end
function stub:get_progress(a) slow();return {status=200,body={progress='saved',document=a.document}} end
function stub:authorize() slow();return {status=200,body={authenticated=true}} end
local c=setmetatable({client=stub},{__index=client})
local done=0
c:update_progress('u','p','hash','loc',0.42,'device','id',function(ok,body) assert(ok and body.percent==0.42 and processIdentity()==pid);done=done+1 end,123)
c:get_progress('u','p','hash','device','id',function(ok,body) assert(ok and body.progress=='saved' and body.document=='hash');done=done+1 end)
require('cwng_network_worker').start(function()local ok,b=require('cwng_network_worker').await(function() return c:authorize('u','p') end);assert(ok and b.authenticated);done=done+1 end)()
assert(done==0 and standbyHolds()==3)
local responsive=false
ui:scheduleIn(0,function()assert(done==0);responsive=true end)
run_until(function()return done==3 end)
assert(responsive and standbyHolds()==0)
function stub:update_progress() slow();error('timeout') end
package.loaded.logger.warn=function()end
local failed=false
c:update_progress('u','p','hash','loc',0.42,'device','id',function(ok,b,why)assert(not ok and why);failed=true end,123)
run_until(function()return failed end)
assert(standbyHolds()==0)
print('PASS: delayed push, pull and auth ran in the worker; UI input callback ran first; failure reached parent.')
package.loaded['socket.http']={request=function(req)
    slow()
    req.sink('ebook')
    req.sink(nil)
    return 1,200,{['content-length']='5'},'OK'
end}
package.loaded['socket']={skip=function(n,...)return select(n+1,...)end}
package.loaded['mime']={b64=function()return 'test' end}
package.loaded['ltn12']={sink={file=function(f)return function(chunk)if chunk then f:write(chunk) else f:close() end return 1 end end}}
c.service_url='https://test.invalid'
local target=os.tmpname()
local downloads=0
local worker=require('cwng_network_worker')
worker.start(function()
 local ok,len=c:download_file('u','p','device','id','/book',target,{2,5})
 assert(ok and len==5)
 downloads=downloads+1
end)()
worker.start(function()
 local ok,_,_,reason=c:download_file('u','p','device','id','/book',target,{2,5})
 assert(not ok and reason=='download already in progress')
 downloads=downloads+1
end)()
assert(downloads==1)
run_until(function()return downloads==2 end)
local f=assert(io.open(target,'rb'));assert(f:read('*a')=='ebook');f:close();os.remove(target)
assert(standbyHolds()==0)
print('PASS: streamed download completed with duplicate transfer excluded.')

print('network_worker transport tests passed')
