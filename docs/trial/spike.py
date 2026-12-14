# THROWAWAY feasibility spike: undo each changed piece, re-run tests, see if anything notices.
import subprocess,re,sys,os,io,tarfile,shutil,time,ast,tempfile
from concurrent.futures import ThreadPoolExecutor
R=r"D:\GitHub\Gaame_of_Life"; PY=R+r"\.venv\Scripts\python.exe"
def git(*a): return subprocess.run(["git","-c","safe.directory=*","-c","core.autocrlf=false","-C",R,*a],capture_output=True,check=True).stdout
env=dict(os.environ,PYTHONDONTWRITEBYTECODE="1",SDL_VIDEODRIVER="dummy",SDL_AUDIODRIVER="dummy"); env.pop("PYTHONPATH",None)
def run(c,over):
    d=tempfile.mkdtemp(prefix="undo_")
    try:
        tarfile.open(fileobj=io.BytesIO(git("archive",c))).extractall(d,filter="data")
        for p,b in over.items():
            f=os.path.join(d,p)
            if b is None: os.remove(f)
            else: open(f,"wb").write(b)
        t=time.time()
        try: r=subprocess.run([PY,"-m","pytest","-q","-x","-p","no:cacheprovider"],cwd=d,env=env,capture_output=True,timeout=90)
        except subprocess.TimeoutExpired: return "timeout",90,""
        return r.returncode,time.time()-t,r.stdout.decode(errors="replace")
    finally: shutil.rmtree(d,ignore_errors=True)
def show(c,p):
    try: return git("show",f"{c}:{p}")
    except subprocess.CalledProcessError: return None
def nodoc(b):
    t=ast.parse(b)
    for n in ast.walk(t):
        if isinstance(n,(ast.Module,ast.FunctionDef,ast.ClassDef)) and n.body and isinstance(n.body[0],ast.Expr) and isinstance(getattr(n.body[0],"value",None),ast.Constant): n.body=n.body[1:]
    return ast.dump(t)
def units(c,p):
    o,n=show(c+"^",p),show(c,p)
    if o is None or n is None: return []
    O,N=o.split(b"\n"),n.split(b"\n"); hs=[]
    for m in re.finditer(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@",git("diff","-U0",c+"^",c,"--",p),re.M):
        a,b,x,y=[int(v) if v is not None else 1 for v in m.groups()]
        a=a if b==0 else a-1; x=x if y==0 else x-1
        if hs and x-hs[-1][3]<=2: hs[-1][1]=a+b; hs[-1][3]=x+y
        else: hs.append([a,a+b,x,x+y])
    return [(p,x+1,y,b"\n".join(N[:x]+O[a:b]+N[y:]),n,b"\n".join(N[x:y]).decode()) for a,b,x,y in hs]
tot={}; T=time.time(); runs=0
for c in sys.argv[1:]:
    files=[p for p in git("diff","--name-only",c+"^",c).decode().split() if p.endswith(".py") and not p.startswith("tests/")]
    print("\n==",git("log","-1","--format=%h %s",c).decode().strip())
    b=run(c,{}); runs+=1
    if b[0]!=0: print("  baseline fails",b[2][-300:]); continue
    allr=run(c,{p:show(c+"^",p) for p in files}); runs+=1
    print(f"  baseline ok {b[1]:.1f}s | undo EVERYTHING -> {'tests still pass' if allr[0]==0 else 'tests fail'}")
    def judge(u):
        p,x,y,rev,new,txt=u
        try:
            if nodoc(rev)==nodoc(new): return "docs-only",0,""
        except SyntaxError: return "breaks-syntax",0,""
        r=run(c,{p:rev}); return ("UNNOTICED" if r[0]==0 else "noticed" if r[0]==1 else f"load-error/{r[0]}"),1,r[2]
    us=[u for p in files for u in units(c,p)]
    with ThreadPoolExecutor(4) as ex: res=list(ex.map(judge,us))
    for u,(v,k,_) in zip(us,res):
        runs+=k; tot[v]=tot.get(v,0)+1
        print(f"  {v:14} {u[0]}:{u[1]}-{u[2]}  {u[5].strip().splitlines()[0][:70] if u[5].strip() else '(pure deletion)'}")
print("\nTOTAL",tot,"runs",runs,f"wall {time.time()-T:.0f}s")
