/* Renderer of the literature-network page. The page data is the one
   JSON script element `graph-data`: `dataset` (the rows and tables of the payload adapter), `atlas` (topic clusters with
   the build-time regions and positions), `paths` (the build-time routes of the overview), `webAccess`, `ui` (the
   project's vocabulary and labels) and `base` (the extent of the overview). Dataset text reaches the DOM through
   `esc` or text APIs only. */
const GRAPH=JSON.parse(document.getElementById('graph-data').textContent);
/* Coordinates are in SVG-world units. Edges are routed against the nodes
   and visible labels; a shared grid keeps re-routing cheap during exploration. */
const NetLayout = (() => {
  const base = GRAPH.base;
  const len = (p,q) => Math.hypot(q[0]-p[0],q[1]-p[1]);
  const clip = (u,lo,hi) => Math.max(lo,Math.min(hi,u));
  const xyz = n => [n.x,n.y];
  const field = new WeakMap();
  let lastField=null;
  const cellSize = 18, chunkSize = 72;
  const DELTAS = [[1,0],[-1,0],[0,1],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]];

  function blockedCircle(p,q,c) {
    const dx=q[0]-p[0],dy=q[1]-p[1],s=dx*dx+dy*dy;
    const t=s?clip(((c.x-p[0])*dx+(c.y-p[1])*dy)/s,0,1):0;
    return (p[0]+t*dx-c.x)**2+(p[1]+t*dy-c.y)**2<c.r*c.r;
  }
  function insideBox(p,b) {
    return p[0]>=b.l && p[0]<=b.r && p[1]>=b.t && p[1]<=b.b;
  }
  function blockedBox(p,q,b) {
    let lo=0, hi=1;
    for (const [u,v,a,z] of [[p[0],q[0],b.l,b.r],[p[1],q[1],b.t,b.b]]) {
      const d=v-u;
      if (!d) { if (u<a || u>z) return false; continue; }
      const s=(a-u)/d,t=(z-u)/d;
      lo=Math.max(lo,Math.min(s,t));hi=Math.min(hi,Math.max(s,t));
      if (hi<lo) return false;
    }
    return true;
  }
  // The target and source are clipped to their displayed shape. Obstacles have a
  // small extra margin so borders do not touch arrowheads or the lettering.
  function setup(nodes) {
    const stamp=nodes.map(n=>[n.id,n.x,n.y,n.r,n.box&&[n.box.x,n.box.y,n.box.w,n.box.h]]).join('|');
    if(lastField && lastField.stamp===stamp){field.set(nodes,lastField);return lastField}
    const bins=new Map(), all=[];
    function put(o,b) {
      o.serial=all.length;o.bound=b;all.push(o);
      for(let x=Math.floor(b.l/chunkSize);x<=Math.floor(b.r/chunkSize);x++)
        for(let y=Math.floor(b.t/chunkSize);y<=Math.floor(b.b/chunkSize);y++){
          const k=x+','+y;if(!bins.has(k))bins.set(k,[]);bins.get(k).push(o);
        }
    }
    for(const n of nodes){
      const r=n.r+2.1;
      put({id:n.id,x:n.x,y:n.y,r},{l:n.x-r,t:n.y-r,r:n.x+r,b:n.y+r});
      if(n.box){const a=n.box,b={l:a.x-2,t:a.y-2,r:a.x+a.w+2,b:a.y+a.h+2};put({id:n.id,box:b},b)}
    }
    const bnd={l:Math.min(0,...nodes.map(n=>n.x))-160,r:Math.max(base.width,...nodes.map(n=>n.x))+160,t:Math.min(0,...nodes.map(n=>n.y))-160,b:Math.max(base.height,...nodes.map(n=>n.y))+160};
    let token=0;
    function visit(p,q,skip,allHits){
      const uid=++token,x0=Math.floor(Math.min(p[0],q[0])/chunkSize),x1=Math.floor(Math.max(p[0],q[0])/chunkSize),y0=Math.floor(Math.min(p[1],q[1])/chunkSize),y1=Math.floor(Math.max(p[1],q[1])/chunkSize);
      function check(arr){
        if(!arr)return false;
        for(const o of arr){
          if(o.seen===uid)continue;o.seen=uid;
          if(skip&&skip(o))continue;
          if(o.box?blockedBox(p,q,o.box):blockedCircle(p,q,o)){
            if(!allHits)return true;allHits.add(o);
          }
        }
        return false;
      }
      if((x1-x0+1)*(y1-y0+1)>all.length/5)return check(all);
      for(let x=x0;x<=x1;x++)for(let y=y0;y<=y1;y++)if(check(bins.get(x+','+y)))return true;
      return false;
    }
    const F={stamp,all,bnd,pass:new Map(),paths:new Map(),intersects:(a,b,skip)=>visit(a,b,skip,null),collect:(a,b,skip,set)=>visit(a,b,skip,set)};
    field.set(nodes,F);lastField=F;return F;
  }

  class MinQueue {
    constructor(){this.a=[]}
    push(key,v){const a=this.a,e=[key,v];let n=a.length;a.push(e);while(n){const m=(n-1)>>1;if(a[m][0]<=key)break;a[n]=a[m];n=m;}a[n]=e;}
    pop(){const a=this.a,first=a[0],end=a.pop();if(!a.length)return first;let n=0;
      while(2*n+1<a.length){let m=2*n+1;if(m+1<a.length&&a[m+1][0]<a[m][0])m++;if(end[0]<=a[m][0])break;a[n]=a[m];n=m;}
      a[n]=end;return first;}
  }
  function search(F,start,goal,skip) {
    const G=cellSize,b=F.bnd,ox=Math.floor(b.l/G)*G,oy=Math.floor(b.t/G)*G;
    const nx=1+Math.ceil((b.r-ox)/G),ny=1+Math.ceil((b.b-oy)/G);
    const pos=k=>[ox+(k%nx)*G,oy+Math.floor(k/nx)*G];
    function anchors(p) {
      const col=Math.round((p[0]-ox)/G),row=Math.round((p[1]-oy)/G),found=[];
      for(const radius of [2,4,7]){
        for(let y=Math.max(0,row-radius);y<=Math.min(ny-1,row+radius);y++)for(let x=Math.max(0,col-radius);x<=Math.min(nx-1,col+radius);x++){
          const k=y*nx+x,q=pos(k);
          if(!F.intersects(q,q,null) && !F.intersects(p,q,skip))found.push([k,len(p,q)]);
        }
        if(found.length)break;
      }
      return found;
    }
    const ends=new Map(anchors(goal));if(!ends.size)return null;
    const queue=new MinQueue(),dist=new Map(),prev=new Map(),closed=new Set();
    for(const [k,w]of anchors(start)){dist.set(k,w);prev.set(k,-1);queue.push(w+len(pos(k),goal),k);}
    while(queue.a.length) {
      const k=queue.pop()[1];if(closed.has(k))continue;closed.add(k);
      const a=pos(k),cur=dist.get(k);
      if(ends.has(k)) {
        const path=[goal];let t=k;while(t!==-1){path.push(pos(t));t=prev.get(t);}path.push(start);path.reverse();
        const out=[start];let j=0;
        while(j<path.length-1){let v=path.length-1;while(v>j+1&&F.intersects(path[j],path[v],skip))v--;out.push(path[v]);j=v;}
        return out;
      }
      const col=k%nx,row=Math.floor(k/nx);
      for(const v of DELTAS){
        const x=col+v[0],y=row+v[1];if(x<0||x>=nx||y<0||y>=ny)continue;
        const n=y*nx+x;if(closed.has(n))continue;
        const w=cur+((v[0]&&v[1])?1.41421356237:1)*G;
        if(w>=(dist.get(n)||Infinity))continue;
        const p=pos(n),cache=(k<n?k+' '+n:n+' '+k);
        let ok=F.pass.get(cache);if(ok===undefined){ok=!F.intersects(a,p,null);F.pass.set(cache,ok);}
        if(!ok)continue;
        prev.set(n,k);dist.set(n,w);queue.push(w+len(p,goal),n);
      }
    }
    return null;
  }

  const radians=d=>d*Math.PI/180;
  const wrap=a=>Math.atan2(Math.sin(a),Math.cos(a));
  function radiusAlong(n,ux,uy){
    const sides={triangle:3,square:4,octagon:8,pentagon:5}[n.shape];
    if(sides){
      const angle=sides===4?Math.PI/4:-Math.PI/2;
      let dot=0;for(let i=0;i<sides;i++){const a=angle+(2*i+1)*Math.PI/sides;dot=Math.max(dot,ux*Math.cos(a)+uy*Math.sin(a))}
      return n.r*Math.cos(Math.PI/sides)/dot;
    }
    if(n.shape==='methodGroupBox')return Math.min(n.r/Math.abs(ux||1e-12),.71*n.r/Math.abs(uy||1e-12));
    if(n.shape==='diamond')return n.r/(Math.abs(ux)+Math.abs(uy));
    if(n.shape==='hexagon'){
      const apothem=n.r*Math.sqrt(3)/2;
      return apothem/Math.max(Math.abs(uy),Math.sqrt(3)*Math.abs(ux)/2+Math.abs(uy)/2);
    }
    return n.r;
  }
  function port(n,angle,reach){
    const x=Math.cos(angle),y=Math.sin(angle),r=radiusAlong(n,x,y)+1.65;
    return {start:[n.x+x*r,n.y+y*r],gate:[n.x+x*(r+reach),n.y+y*(r+reach)],angle};
  }

  // Small local fans separate near-parallel edges. Each port stays inside a
  // narrow cone around its own destination, even at a highly connected hub.
  function prepare(nodes,edges){
    const F=setup(nodes), byId=new Map(nodes.map(n=>[n.id,n]));
    const E=edges.map((e,i)=>Array.isArray(e)?{id:'E'+i,a:e[0],b:e[1]}:e);
    const key=E.map(e=>e.id+'/'+e.a+'/'+e.b).join('|');
    if(key===F.portStamp)return F;
    F.portStamp=key;F.ports=new Map();F.paths.clear();
    const directions=new Set(E.map(e=>e.a+'~'+e.b));
    const adjacent=new Map(nodes.map(n=>[n.id,[]]));
    for(const e of E){
      if(!byId.has(e.a)||!byId.has(e.b)||e.a===e.b)continue;
      const reciprocal=directions.has(e.b+'~'+e.a);
      for(const [n,other,sign] of [[byId.get(e.a),byId.get(e.b),1],[byId.get(e.b),byId.get(e.a),-1]]){
        const angle=Math.atan2(other.y-n.y,other.x-n.x);
        adjacent.get(n.id).push({id:e.id,peer:other.id,angle,target:angle+(reciprocal?sign*radians(9):0),reciprocal,dist:Math.hypot(other.x-n.x,other.y-n.y)});
      }
    }
    const offsets=[0,2,-2,4,-4,6,-6,8,-8,11,-11,14,-14,18,-18,22,-22].map(radians);
    for(const n of nodes){
      const used=[];
      const around=adjacent.get(n.id).sort((p,q)=>Number(q.reciprocal)-Number(p.reciprocal)||p.angle-q.angle||String(p.id).localeCompare(String(q.id)));
      for(const e of around){
        let best=null,cost=Infinity;
        for(const delta of offsets){
          const a=e.target+delta,d=wrap(a-e.angle);
          if(Math.abs(d)>radians(23))continue;
          const reach=e.reciprocal?Math.min(46,e.dist*.14):7.5;
          let q=port(n,a,reach);
          const skip=o=>o.id===n.id&&!o.box;
          const blocked=F.intersects(q.start,q.gate,skip);
          if(blocked&&reach>8)q=port(n,a,7.5);
          const collision=F.intersects(q.start,q.gate,skip)?10000:0;
          const nearest=used.reduce((v,b)=>Math.min(v,Math.abs(wrap(b-a))),Math.PI);
          const crowd=Math.max(0,radians(6)-nearest)/radians(1);
          const score=Math.pow(delta/radians(1),2)*.10+crowd*crowd+collision+(blocked?4:0);
          if(score<cost){best=q;cost=score}
        }
        used.push(best.angle);
        F.ports.set(n.id+'@'+e.id,best);
        if(!F.ports.has(n.id+'|'+e.peer))F.ports.set(n.id+'|'+e.peer,best);
      }
    }
    return F;
  }

  function skirt(o){
    if(o.skirt)return o.skirt;
    if(o.box){
      const b=o.box,f=2.6;
      o.skirt=[[b.l-f,b.t-f],[b.r+f,b.t-f],[b.r+f,b.b+f],[b.l-f,b.b+f]];
    }else{
      const radius=(o.r+1)/Math.cos(Math.PI/8);
      o.skirt=Array.from({length:8},(_,j)=>[o.x+Math.cos(j*Math.PI/4)*radius,o.y+Math.sin(j*Math.PI/4)*radius]);
    }
    return o.skirt;
  }
  function hits(p,q,o){return o.box?blockedBox(p,q,o.box):blockedCircle(p,q,o)}
  function forwards(p,q,d){return (q[0]-p[0])*d[0]+(q[1]-p[1])*d[1]>=-.02}
  // Find visibility paths using just the obstacles involved in this edge.
  // Further obstacles are added when the proposed detour runs into them.
  function localPath(F,start,goal,skip,forward){
    const obstacles=new Set();F.collect(start,goal,skip,obstacles);
    if(!obstacles.size)return [start,goal];
    const reverse=[-forward[0],-forward[1]];
    // Entry/exit shoulders allow a perpendicular dodge in front of an endpoint
    // label, including when its nearest free corner is slightly behind the gate.
    function sightPath(blockers){
      const pts=[start,goal];
      for(const o of blockers)pts.push(...skirt(o));
      for(const [origin,dir]of [[start,forward],[goal,reverse]]){
        const perp=[-dir[1],dir[0]];
        for(const o of blockers){
          if(!o.box||o.id!==skip.startID&&o.id!==skip.endID)continue;
          for(const c of skirt(o)){
            const dx=c[0]-origin[0],dy=c[1]-origin[1],along=dx*dir[0]+dy*dir[1];
            if(along>5||along< -140)continue;
            const side=dx*perp[0]+dy*perp[1],k=side+Math.sign(side||1)*2.5;
            pts.push([origin[0]+perp[0]*k+dir[0],origin[1]+perp[1]*k+dir[1]]);
          }
        }
      }
      const queue=new MinQueue(),n=pts.length,cost=new Float64Array(n).fill(Infinity),prev=new Int16Array(n).fill(-1),closed=new Uint8Array(n);
      cost[0]=0;queue.push(len(start,goal),0);
      while(queue.a.length){
        const i=queue.pop()[1];if(closed[i])continue;
        if(i===1){const path=[];let cur=i;while(cur>=0){path.push(pts[cur]);cur=prev[cur]}return path.reverse()}
        closed[i]=1;
        for(let k=1;k<n;k++){
          if(closed[k]||k===i)continue;
          const u=pts[i],v=pts[k],nc=cost[i]+len(u,v);
          if(nc>=cost[k]||i===0&&!forwards(u,v,forward)||k===1&&!forwards(v,u,reverse))continue;
          if(blockers.some(o=>hits(u,v,o)))continue;
          cost[k]=nc;prev[k]=i;queue.push(nc+len(v,goal),k);
        }
      }
      return null;
    }
    for(let j=0;j<7;j++){
      const path=sightPath([...obstacles]);if(!path)break;
      const count=obstacles.size;
      for(let k=1;k<path.length;k++)F.collect(path[k-1],path[k],skip,obstacles);
      if(obstacles.size===count)return path;
      if(obstacles.size>65)break;
    }
    return search(F,start,goal,skip);
  }


  function radialDetour(F,start,goal,skip){
    const trace=[start,goal],recent=new Set();
    for(let step=0;step<90;step++){
      let problem=null;
      for(let j=1;j<trace.length&&!problem;j++){
        const a=trace[j-1],b=trace[j],hits=new Set();F.collect(a,b,skip,hits);
        if(!hits.size)continue;
        let first=null,best=Infinity;
        for(const o of hits){
          const z=o.bound,px=Math.max(z.l,Math.min(a[0],z.r)),py=Math.max(z.t,Math.min(a[1],z.b));
          const distance=(px-a[0])**2+(py-a[1])**2;
          if(distance<best){best=distance;first=o;}
        }
        problem={a,b,j,obstacle:first};
      }
      if(!problem)return trace;
      const {a,b,j,obstacle:o}=problem,key=[o.serial,...a,...b].join(',');
      if(recent.has(key))return null;recent.add(key);
      const box=o.bound,margin=3.5,l=box.l-margin,r=box.r+margin,t=box.t-margin,bt=box.b+margin;
      const corners=[[l,t],[r,t],[r,bt],[l,bt]],v=[...corners.map(z=>[z])];
      for(let i=0;i<4;i++)for(const k of [1,3])v.push([corners[i],corners[(i+k)%4]]);
      let best=null,cost=Infinity;
      for(const detour of v){
        const way=[a,...detour,b];
        let length=0,blocked=false;
        for(let k=1;k<way.length;k++){
          if(hits(way[k-1],way[k],o)){blocked=true;break}
          length+=len(way[k-1],way[k]);
        }
        if(!blocked&&length<cost){cost=length;best=detour;}
      }
      if(!best)return null;trace.splice(j,0,...best);
    }
    return null;
  }

  function route(from,to,nodes,opts={}){
    const F=field.get(nodes)||setup(nodes),key=from.id+'@'+to.id+'@'+(opts.id||'');
    if(F.paths.has(key))return F.paths.get(key);
    const a=xyz(from),b=xyz(to),distance=Math.max(.001,len(a,b)),dx=(to.x-from.x)/distance,dy=(to.y-from.y)/distance;
    const getPort=(n,peer,angle)=>(F.ports&&(F.ports.get(n.id+'@'+opts.id)||F.ports.get(n.id+'|'+peer.id)))||port(n,angle,7.5);
    const angle=Math.atan2(dy,dx),pa=getPort(from,to,angle),pb=getPort(to,from,angle+Math.PI);
    // A user can drag a node directly into another label. Such a box has
    // to be exited once. The node bodies and all other boxes remain obstacles.
    const skip=o=>o.box?(insideBox(pa.gate,o.box)||insideBox(pb.gate,o.box)):
      (o.id===from.id&&Math.hypot(pa.gate[0]-o.x,pa.gate[1]-o.y)<o.r||o.id===to.id&&Math.hypot(pb.gate[0]-o.x,pb.gate[1]-o.y)<o.r);
    skip.startID=from.id;skip.endID=to.id;
    const middle=(opts.radial?radialDetour(F,pa.gate,pb.gate,skip):null)||localPath(F,pa.gate,pb.gate,skip,[dx,dy])||[pa.gate,pb.gate];
    const points=[pa.start,...middle,pb.start].filter((p,i,arr)=>!i||len(p,arr[i-1])>.02);
    const p=points[0],q=points[points.length-1],label={x:(p[0]+q[0])/2,y:(p[1]+q[1])/2,angle:angle*180/Math.PI};
    const d=points.map((x,i)=>(i?'L':'M')+x[0].toFixed(2)+' '+x[1].toFixed(2)).join(' ');
    const result={d,points,label,mx:label.x,my:label.y,angle:label.angle};
    F.paths.set(key,result);return result;
  }
  function place(anchor,ids,nodes,opts={}) {
    const out={},taken=nodes.slice(),baseRadius=opts.distance||opts.radius||84;
    const idHash=s=>Array.from(String(s)).reduce((v,c)=>(Math.imul(v,31)+c.charCodeAt(0))|0,0)>>>0;
    const initial=idHash(anchor.id)%360*Math.PI/180;
    for(const [i,id]of ids.entries()){
      let best=null,value=-Infinity;const phase=initial+i*2.3999632297;
      for(let ring=0;ring<5;ring++){
        const R=baseRadius*(1+ring*.54);
        for(let z=0;z<28;z++){
          const a=phase+2*Math.PI*z/28,x=anchor.x+Math.cos(a)*R,y=anchor.y+Math.sin(a)*R;
          const margin=Math.min(x-16,base.width-16-x,y-16,base.height-16-y);
          let clear=Infinity,edge=Infinity;
          for(const n of taken){
            if(n.id===anchor.id)continue;
            clear=Math.min(clear,Math.hypot(x-n.x,(y-n.y)*1.22)-(n.r||7));
            if(n.box){const b=n.box,d=Math.hypot(Math.max(0,b.x-x,x-b.x-b.w),Math.max(0,b.y-y,y-b.y-b.h));clear=Math.min(clear,d);}
            const sx=x-anchor.x,sy=y-anchor.y,t=clip(((n.x-anchor.x)*sx+(n.y-anchor.y)*sy)/(R*R),.02,.98);
            edge=Math.min(edge,Math.hypot(n.x-anchor.x-sx*t,n.y-anchor.y-sy*t)-(n.r||7));
          }
          const score=Math.min(clear,70)+.35*Math.min(edge,22)+Math.min(0,margin)*5-ring*18+Math.cos(a-phase)*2;
          if(score>value){value=score;best=[x,y]}
        }
      }
      out[id]=best;taken.push({id,x:best[0],y:best[1],r:opts.nodeRadius||13});
    }
    return out;
  }
  return {base,route,place,prepare};
})();

const D=GRAPH.dataset,U=GRAPH.ui;
const $=s=>document.querySelector(s);
const esc=s=>String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
// A link target is an http(s) address or a genuinely relative path (a PDF below `pdf_base`, a resource file) as the
// browser normalises it; another scheme, a root path (`/x`) or a host (`//x`) is dropped and its anchor left out.
const safeUrl=u=>{
 const t=String(u||'').replace(/^[\u0000- ]+/,'').replace(/[\t\n\r]/g,'');
 let url;try{url=new URL(t,'file:///page/')}catch(error){return ''}
 return /^https?:$/.test(url.protocol)||(url.protocol==='file:'&&t&&!/^[a-z][a-z0-9+.-]*:|^[\/\\]/i.test(t))?t:'';
};
const norm=s=>String(s||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
const resourceTypes={
 benchmark:{single:'Benchmark',plural:'Benchmarks',shape:'triangle',sides:3,angle:-Math.PI/2,fill:'var(--graph-benchmark-fill)',stroke:'var(--graph-benchmark-line)',ink:'var(--graph-benchmark-ink)',hint:'Vergleichsaufgaben mit festgelegten Daten, Metriken oder Auswertungsprotokollen.'},
 dataset:{single:'Datensatz',plural:'Datensätze',shape:'square',sides:4,angle:Math.PI/4,fill:'var(--graph-dataset-fill)',stroke:'var(--graph-dataset-line)',ink:'var(--graph-dataset-ink)',hint:'Datensammlungen zur Modellentwicklung oder Validierung. Der Knotendetailbereich verlinkt den Datenzugang.'},
 software:{single:'Software',plural:'Software',shape:'octagon',sides:8,angle:-Math.PI/2,fill:'var(--graph-software-fill)',stroke:'var(--graph-software-line)',ink:'var(--graph-software-ink)',hint:'Forschungssoftware und Frameworks. Die Links führen zum Projekt oder zur veröffentlichten Implementierung.'},
 industrial:{single:'Industrielösung',plural:'Industrielösungen',shape:'pentagon',sides:5,angle:-Math.PI/2,fill:'var(--graph-industry-fill)',stroke:'var(--graph-industry-line)',ink:'var(--graph-industry-ink)',hint:'Angebote von Industrieanbietern. Die Details nennen Verfahren und Zugang.'}
};
const activeResourceKinds=Object.keys(resourceTypes).filter(k=>D.resources.some(r=>r.kind===k));
const resourceById=Object.fromEntries(D.resources.map(r=>[r.id,r]));
const originalWorks=Object.fromEntries(D.papers.map(p=>[p.id,p]));
function resourceOrigin(r,short=false){
 if(r.cite)return r.cite;
 if(r.provider||r.year)return [r.provider,r.year].filter(Boolean).join(' · ');
 const p=originalWorks[r.work];
 return p?(short?'Paper '+p.year:'Begleitpaper · '+p.cite):'';
}
const typeTags={benchmark:'Benchmark',dataset:'Datensatz',software:'Software',industrial:'Software'};
function resourceTags(r){
 const inherited=originalWorks[r.work]?.tags||[],input=r.tags||inherited;
 return [...new Set([typeTags[r.kind],...input.filter(t=>D.methodNames[t])])];
}
const entities=D.papers.concat(D.resources.map(r=>({
 id:r.id,title:r.description,shortMethod:r.resource,method:r.resource,
 tags:resourceTags(r),core:false,year:Number(r.year)||0,pdf:null,web:r.links[0]?.url||'',
 cite:[resourceTypes[r.kind].single,r.provider,r.year].filter(Boolean).join(' · ')
})));
const resourceEdges=[];

function addResourceEdge(r,p,role,detail,origin,pg,item){
 if(!p)return;
 const fromResource=['method','implements','methodReference'].includes(role);
 const t=role==='describes'?'resourceDoc':'resourceLink';
 const a=fromResource?r.id:p,b=fromResource?p:r.id,id='R-'+a+'-'+b+'-'+t;
 let edge=resourceEdges.find(e=>e.id===id);
 if(!edge){edge={id,a,b,t,resourceId:r.id,workId:p,references:[]};resourceEdges.push(edge)}
 edge.references.push({role,detail,origin,pg,item});
}
for(const r of D.resources){
 addResourceEdge(r,r.work,'describes',r.workReason||'',r.source,r.pg,r.workItem);
 for(const use of r.connections)addResourceEdge(r,use.work,use.type,use.reason,use.source,use.pg,use.item);
}
function nodeCategoryMark(key,x,y,r,paleInk){
 const common=' class="nodeCategoryMark" aria-hidden="true" pointer-events="none"';
 if(key==='software'){
  const d=['M',x-.21*r,y-.32*r,'L',x-.53*r,y,x-.21*r,y+.32*r,
           'M',x+.21*r,y-.32*r,'L',x+.53*r,y,x+.21*r,y+.32*r].join(' ');
  return '<path'+common+' d="'+d+'" fill="none" stroke="#142525" stroke-width="'+r*.16+'" stroke-linecap="round" stroke-linejoin="round"/>';
 }
 const tier=tierStatus[key],label=key==='topic'?'?':tier?.code;
 if(!label)return '';
 const size=(label.length>2?2.1/label.length:label.length===2?.91:1.17)*r,ink=paleInk||(tier?.index===0?'#ffffff':'#142525');
 return '<text'+common+' x="'+x+'" y="'+(y+.35*size)+'" text-anchor="middle" fill="'+ink+'" stroke="none" font-family="Arial,sans-serif" font-size="'+size+'" font-weight="700">'+esc(label)+'</text>';
}

function resourceIcon(k){
 const spec=resourceTypes[k],points=Array.from({length:spec.sides},(_,i)=>{
  const a=spec.angle+i*2*Math.PI/spec.sides;return [(8+6.9*Math.cos(a)).toFixed(1),(8+6.9*Math.sin(a)).toFixed(1)].join(',');
 });
 return '<svg width="14" height="14" viewBox="0 0 16 16" class="resourceIcon" aria-hidden="true"><polygon points="'+points.join(' ')+'" stroke="'+spec.stroke+'" stroke-width="1.6" fill="'+spec.fill+'"/>'+nodeCategoryMark(k,8,8,6.9)+'</svg>';
}

const papers=Object.fromEntries(entities.map(p=>[p.id,p])),ideas=Object.fromEntries(D.ideas.map(i=>[i.id,i]));
const methodNames=D.methodNames;
const paperTags=id=>papers[id]?papers[id].tags:[];
// Keep the three most recent bibliographic years separate. Adjacent older
// cohorts are grouped, retaining a single consistent light-to-dark sequence.
const validYears=D.papers.map(p=>Number(p.year)).filter(y=>Number.isInteger(y)&&y>0);
const recentYear=validYears.length?Math.max(...validYears):0;
function yearRangeLabel(start,end){
 const last=Math.floor(start/100)===Math.floor(end/100)?String(end).slice(-2):String(end);
 return start+'–'+last;
}
const publicationPeriods=[
 {key:'yearEarly',max:recentYear-8,label:'bis '+(recentYear-8),fill:'var(--graph-year-0-fill)',stroke:'var(--graph-year-0-line)'},
 {key:'year'+(recentYear-5),max:recentYear-5,label:yearRangeLabel(recentYear-7,recentYear-5),fill:'var(--graph-year-1-fill)',stroke:'var(--graph-year-1-line)'},
 {key:'year'+(recentYear-3),max:recentYear-3,label:yearRangeLabel(recentYear-4,recentYear-3),fill:'var(--graph-year-2-fill)',stroke:'var(--graph-year-2-line)'},
 {key:'year'+(recentYear-2),max:recentYear-2,label:String(recentYear-2),fill:'var(--graph-year-3-fill)',stroke:'var(--graph-year-3-line)'},
 {key:'year'+(recentYear-1),max:recentYear-1,label:String(recentYear-1),fill:'var(--graph-year-4-fill)',stroke:'var(--graph-year-4-line)'},
 {key:'year'+recentYear,max:recentYear,label:String(recentYear),fill:'var(--graph-year-5-fill)',stroke:'var(--graph-year-5-line)'}
];
if(validYears.length<D.papers.length)publicationPeriods.push({key:'yearUnknown',max:null,label:'ohne Jahr',fill:'var(--graph-year-unknown-fill)',stroke:'var(--graph-year-unknown-line)'});
function publicationYearKey(year){
 if(!Number.isInteger(Number(year))||Number(year)<=0)return 'yearUnknown';
 return publicationPeriods.find(period=>period.max!==null&&Number(year)<=period.max)?.key;
}
const activePeriods=publicationPeriods.filter(period=>D.papers.some(p=>publicationYearKey(p.year)===period.key));
const periodKeys=activePeriods.map(period=>period.key);
const periodStatus=Object.fromEntries(activePeriods.map(p=>[p.key,{text:p.label,fill:p.fill,stroke:p.stroke}]));
// The project's tiers in authored order; tiers beyond the palette take its last colour.
const tierDefinitions=U.tiers.map((t,index)=>{const c=Math.min(index,U.tierColors-1);
 return {code:t.code,label:t.label,core:t.core,index,fill:'var(--graph-tier-'+c+'-fill)',stroke:'var(--graph-tier-'+c+'-line)',ink:'var(--graph-tier-'+c+'-ink)'}});
// The tier colouring's entries: the tiers and, when works of a project with tiers have none, one for those (key 'tier').
const tierEntries=tierDefinitions.slice();
if(tierEntries.length&&D.papers.some(p=>!tierDefinitions.some(t=>t.code===D.paperTiers[p.id])))
 tierEntries.push({code:'',label:'Ohne Stufe',fill:'var(--graph-tier-none-fill)',stroke:'var(--graph-tier-none-line)'});
const tierKeys=tierEntries.map(t=>'tier'+t.code);
const tierStatus=Object.fromEntries(tierEntries.map(t=>['tier'+t.code,{...t,text:[t.code,t.label].filter(Boolean).join(' · ')}]));
const tierKeyOf=id=>tierStatus['tier'+D.paperTiers[id]]?'tier'+D.paperTiers[id]:'tier';
// The disc of a work without a PDF link: almost unfilled inside its unchanged ring; a browser without color-mix keeps the fill.
const lacksPdf=id=>Boolean(originalWorks[id])&&!originalWorks[id].pdf;
const paleDisc=(id,fill)=>lacksPdf(id)?' data-no-pdf style="fill:color-mix(in srgb,'+fill+' 6%,var(--graph-bg,#fff))"':'';
const paperModeKeys={year:periodKeys,tier:tierKeys};
const savedPaperSelections={year:new Set(periodKeys),tier:new Set(tierKeys)};
function paperModeOf(key){
 return tierStatus[key]?'tier':periodStatus[key]?'year':null;
}
function currentLegendNodeKinds(){
 return legendNodeKinds.filter(k=>!paperModeOf(k)||paperModeOf(k)===S.paperColorMode);
}
function switchPaperMode(mode,selectedKey,solo){
 const active=S.nodeKinds,old=S.paperColorMode;
 savedPaperSelections[old]=new Set(paperModeKeys[old].filter(k=>active.has(k)));
 for(const k of paperModeKeys[old])active.delete(k);
 S.paperColorMode=mode;
 if(solo)active.clear();
 const selected=selectedKey?[selectedKey]:savedPaperSelections[mode];
 for(const k of selected)active.add(k);
}

const kind={
 task:{v:'gliedert sich in',c:'var(--graph-edge-task)',d:'5 4',description:'Der Pfeil führt von der Leitfrage zu einer Methodengruppe, von einer Gruppe zu einer Untergruppe oder von einer Gruppe zu einem ihrer konkreten Bausteine.'},
 belongs:{v:'zeigt Baustein',c:'var(--graph-edge-belongs)',description:'Die Arbeit beschreibt eine konkrete Anwendung, Entwicklung oder Prüfung dieses Bausteins. Die Fundstelle zeigt, was genau gemacht wurde.'},
 extends:{v:'baut auf',c:'var(--graph-edge-extends)',description:'Die Arbeit greift eine konkrete Methode, Datenbasis, Versuchsanordnung oder einen Trainingsschritt aus der Bezugsarbeit auf. Im Beleg steht, was sie übernimmt oder weiterentwickelt.'},
 compares:{v:'vergleicht mit',c:'var(--graph-edge-compares)',d:'7 3',description:'Die Arbeit vergleicht eigene Ergebnisse mit einer Methode, Messung oder publizierten Vergleichszahl aus der Bezugsarbeit.'},
 cites:{v:'verweist auf',c:'var(--graph-edge-cites)',d:'2.5 3.5',description:'Die Arbeit führt die Bezugsarbeit im Text an, etwa zur Einordnung des Forschungsstands.'},
 resourceDoc:{v:'beschreibt',c:'var(--graph-edge-describes)',d:'6 3',description:'Die Publikation beschreibt den verknüpften Datensatz, Benchmark oder die Software.'},
 resourceLink:{v:'bezieht sich auf',c:'var(--graph-edge-resource)',d:'9 3',description:'Die Arbeit verwendet die Ressource, oder die Ressource bezieht sich auf eine Methodenpublikation. Die Beschriftung am Pfeil nennt die belegte Verwendung, Implementierung oder Referenz.'}
};
const directional=()=>true;
function literatureType(role){return ['inherit','uses','extends'].includes(role)?'extends':role}
function evidenceExplanation(e){
 return {inherit:'Übernahme eines Bausteins',uses:'Verwendung in dieser Arbeit',extends:'Methodische Weiterentwicklung',compares:'Vergleich',cites:'Literaturverweis'}[e.evidenceRole]||kind[e.t].v;
}
function edgePhrase(e){
 if(e.resourceId){
  const roles=e.references.map(n=>n.role);
  if(roles.includes('implements')||roles.includes('method'))return 'implementiert die Methode aus';
  if(roles.includes('methodReference'))return 'verweist auf';
  if(roles.includes('uses'))return 'verwendet';
 }
 if(e.evidenceRole==='inherit')return 'übernimmt einen Baustein aus';
 if(e.evidenceRole==='uses')return 'verwendet einen Ansatz aus';
 if(e.evidenceRole==='extends')return 'erweitert einen Ansatz aus';
 return kind[e.t].v;
}
// A building block is a node of its own id, which every assignment and component-use row carries (`block`); its name
// only shows. Every block of the project is one, sorted by name, then id; one that no work assigns keeps empty sets.
const blockOrder=(a,b)=>a.name.localeCompare(b.name,'de')||(a.id<b.id?-1:a.id>b.id?1:0);
const groups=new Map(D.blocks.slice().sort(blockOrder).map(b=>[b.id,{id:b.id,name:b.name,ids:new Set(),papers:new Set(),tasks:new Set()}]));
const byItem=new Map(),byTask=new Map(),byPaperGroups=new Map();
for(const [id,rows] of Object.entries(D.comparisons)){
 const keys=[];for(const r of rows){const aid=r.block,g=groups.get(aid),p=ideas[id].paperId;
  g.ids.add(id);g.papers.add(p);g.tasks.add(r.task);if(!keys.includes(aid))keys.push(aid);
  if(!byTask.has(r.task))byTask.set(r.task,new Set());byTask.get(r.task).add(aid);
  if(!byPaperGroups.has(p))byPaperGroups.set(p,new Set());byPaperGroups.get(p).add(aid);
 }byItem.set(id,keys);
}
const own=new Map(D.papers.map(p=>[p.id,D.ideas.filter(i=>i.paperId===p.id).map(i=>i.id)]));
const rawEdges=D.edges.map((e,j)=>({id:'L'+j,a:e.to,b:e.f,t:literatureType(e.t),evidenceRole:e.t,pg:e.pg,d:e.d,item:e.item,citing:e.to,cited:e.f,citingAnchor:e.citingAnchor,sourceAnchor:e.sourceAnchor}));
const pairKey=(a,b)=>a+'-'+b;
const literaturePairs=new Map(rawEdges.map(e=>[pairKey(e.a,e.b),{base:e,transfers:[]}]));
for(const [index,other] of D.additionalPaperRoles.entries()){
 const pair=literaturePairs.get(pairKey(other.to,other.f));
 if(!pair.otherRoles)pair.otherRoles=[];
 pair.otherRoles.push({...other,id:'E'+index,a:other.to,b:other.f,t:literatureType(other.t),evidenceRole:other.t,citing:other.to,cited:other.f});
}
function paperPairEvidence(pair){return [pair.base,...(pair.otherRoles||[]),...pair.transfers].filter(Boolean)}

function visiblePaperRelation(pair,selectedTypes=S.types){
 const records=paperPairEvidence(pair);
 for(const type of ['extends','compares','cites']){
  if(!selectedTypes.has(type))continue;
  // A transfer record names the reused component and locates it in both papers.
  const preferred=records.find(r=>r.t===type&&r.evidenceRole==='inherit')||records.find(r=>r.t===type);
  if(preferred)return preferred;
 }
 return null;
}
const inherit=D.inheritance.map((e,j)=>{
 const f=ideas[e.fromIdea],t=ideas[e.toIdea];
 const citing=e.citing||t.paperId,cited=e.cited||f.paperId;
 const result={id:'H'+j,a:citing,b:cited,t:'extends',evidenceRole:'inherit',citing,cited,pg:e.page,d:e.detail,item:e.item,fromIdea:f?.id,toIdea:t?.id,fromLabel:e.fromLabel||f?.name,toLabel:e.toLabel||t?.name,citingAnchor:{pg:e.page,label:e.citingLabel||''},sourceAnchor:{pg:e.sourcePage||null,label:e.sourceLabel||''}};
 const key=pairKey(result.a,result.b);
 if(!literaturePairs.has(key))literaturePairs.set(key,{base:null,transfers:[]});
 literaturePairs.get(key).transfers.push(result);
 return result;
});
const membership=[];
for(const [pid,gs] of byPaperGroups)for(const gid of gs){
 const g=groups.get(gid);
 const variants=[...g.ids].filter(id=>ideas[id].paperId===pid);
 membership.push({id:'M-'+pid+'-'+gid,a:pid,b:gid,t:'belongs',variants});
}
const componentUsesByGroup=new Map(),additionalGroupsByPaper=new Map(),componentPairs=new Map();
for(const use of D.componentUses||[]){
 const gid=use.block,pid=use.paper;
 if(!gid||!papers[pid]||byPaperGroups.get(pid)?.has(gid))continue;
 const pair=pairKey(pid,gid);
 if(!componentPairs.has(pair)){
  const edge={id:'U-'+pair,a:pid,b:gid,t:'belongs',sources:[]};
  componentPairs.set(pair,edge);
  if(!componentUsesByGroup.has(gid))componentUsesByGroup.set(gid,[]);
  componentUsesByGroup.get(gid).push(edge);
  if(!additionalGroupsByPaper.has(pid))additionalGroupsByPaper.set(pid,new Set());
  additionalGroupsByPaper.get(pid).add(gid);
 }
 componentPairs.get(pair).sources.push(use);
}
const componentEdges=[...componentPairs.values()];
for(const g of groups.values()){
 g.allPapers=new Set(g.papers);
 for(const e of componentUsesByGroup.get(g.id)||[])g.allPapers.add(e.a);
}

function radialCoverage(id){
 if(mapLayoutMode!=='radial'||S.localMode)return '';
 const clusterPapers=new Set();
 if(topics.has(id)){
  for(const pid of topics.get(id).paperIds)clusterPapers.add(pid);
 }else if(groups.has(id)){
  for(const pid of groups.get(id).allPapers)clusterPapers.add(pid);
 }else if(methodGroups.has(id)){
  for(const [guide,paths] of Object.entries(methodPaths)){
   const items=topics.get(guide).gids;
   for(const path of paths){
    if(!path.includes(id))continue;
    for(const idea of items.get(path[path.length-1])||[])clusterPapers.add(ideas[idea].paperId);
   }
  }
 }else{return ''}
 if(!tierDefinitions.length)return '';
 const counts=Object.fromEntries(tierDefinitions.map(t=>[t.code,0]));
 for(const pid of clusterPapers){const level=D.paperTiers[pid];if(level in counts)counts[level]++}
 return '<p class="radialCoverage"><strong>Zugeordnete Publikationen im Gesamtbestand</strong> '+
   tierDefinitions.map(t=>'<span title="'+esc(t.label)+'">'+esc(t.code)+' '+counts[t.code]+'</span>').join(' · ')+'</p>';
}
function hierarchyText(id){
 const text=D.methodDescriptions[id];
 return (text?'<p class="methodExplanation">'+esc(text)+'</p>':'')+radialCoverage(id);
}
function componentParents(id){
 const examples=D.componentHierarchy.filter(e=>e.a===id||e.b===id);
 if(!examples.length)return '';
 return '<details class="methodComparison"><summary>Einordnung an konkreten Beispielen</summary>'+examples.map(e=>{
  const unique=new Map();
  for(const key of e.evidence){
   const i=ideas[key],p=papers[i.paperId];
   const url=p.pdf?p.pdf+(i.paperPage?'#page='+i.paperPage:''):p.web;
   if(url)unique.set(url,ref(url,p.cite+(p.pdf&&i.paperPage?' · PDF · Seite '+i.paperPage:'')));
  }
  return '<p>'+esc(e.d)+' '+[...unique.values()].join(' · ')+'</p>';
 }).join('')+'</details>';
}
const relationOrder=Object.keys(kind);
// The project's start colouring (year or tier): the state a click on that colouring's legend switch would leave.
const startPaperMode=U.paperColors;
const S={check:'all',paperColorMode:startPaperMode,localMode:false,localCompact:false,localAnchor:null,topic:null,topicPapers:false,nodeKinds:new Set([...paperModeKeys[startPaperMode],'approach','methodGroup','topic',...activeResourceKinds]),sel:null,edge:null,hover:null,hoverEdge:null,expanded:new Set(),activeGroups:new Set(),compare:new Set(),hintVariant:null,types:new Set(Object.keys(kind)),tags:new Set(),allProof:false,zoom:1,cam:null,fit:null,pointer:null,focusDepth:0};
let coordinates;
const clusterAtlas=GRAPH.atlas;
const bakedPaths=GRAPH.paths;
function bakedRoute(p,rev){
 const pts=rev?p.points.slice().reverse():p.points;
 const d=pts.map((x,i)=>(i?'L':'M')+x[0]+' '+x[1]).join(' ');
 const a=pts[0],b=pts[pts.length-1],m=pts[Math.floor(pts.length/2)];
 const angle=Math.atan2(b[1]-a[1],b[0]-a[0])*180/Math.PI;
 return {d,points:pts,label:{x:m[0],y:m[1],angle},mx:m[0],my:m[1],angle};
}
function bakedWires(){
 for(const n of scene.nodes){const q=clusterAtlas.positions[n.id];if(!q||Math.abs(q[0]-n.x)>.5||Math.abs(q[1]-n.y)>.5)return null}
 const cache=new Map();
 for(const e of scene.edges){
  const f=bakedPaths[e.a+'|'+e.b],r=f?null:bakedPaths[e.b+'|'+e.a];
  if(!f&&!r)return null;
  cache.set(e.id,bakedRoute(f||r,!f));
 }
 return cache;
}
const clusterCoordinates=new Map(Object.entries(clusterAtlas.positions).map(([id,xy])=>[id,{x:xy[0],y:xy[1]}]));
let mapLayoutMode='clusters';
coordinates=clusterCoordinates;
function getMapCoordinates(){return mapLayoutMode==='radial'?radialAtlas().positions:clusterCoordinates}
function clusterOf(id){return clusterAtlas.of[id]||'other'}
function clusterInfo(id){return clusterAtlas.groups[clusterOf(id)]||{key:'other',label:U.unassigned,short:U.unassigned,color:'var(--graph-cluster-other)'}}

const topicLabel=()=> 'Methodische Leitfrage';
const topics=new Map(),topicsForGroup=new Map();
const questionText=t=>{const text=D.methodDescriptions[t.id]||'';return norm(text).trim()===norm(t.name).trim()?'':text}; // empty when it only repeats the name
const guideData=D.guides;
const guideForTask=new Map(guideData.map(row=>[row.task,row.id]));
for(const row of guideData){
 topics.set(row.id,{id:row.id,type:'task',name:row.name,task:row.task,gids:new Map(),paperIds:new Set(),aliases:new Set()});
}
for(const [item,entries] of Object.entries(D.comparisons)){
 for(const row of entries){
  const topic=topics.get(guideForTask.get(row.task)),gid=row.block,paper=ideas[item].paperId;
  if(!topic)continue; // an assignment whose task names no guiding question stays with its block only
  if(!topic.gids.has(gid))topic.gids.set(gid,new Set());
  topic.gids.get(gid).add(item);topic.paperIds.add(paper);
  if(!topicsForGroup.has(gid))topicsForGroup.set(gid,new Set());
  topicsForGroup.get(gid).add(topic.id);
  if(ideas[item].question)topic.aliases.add(ideas[item].question);
 }
}
function activateTopic(){S.topic=null;coordinates=getMapCoordinates()}
// The matrices of the project in the order of its settings, each with `names`: code -> label with the empty cell last. A column key names
// one matrix, so one selection by column holds the choices of all of them; a code means only what its own matrix says.
const matrices=U.matrices.map(matrix=>({...matrix,names:Object.fromEntries(matrix.legend)}));
const isRated=(matrix,p)=>matrix.columns.some(([column])=>p.matrix[column]!==U.emptyCell);
const shortCode=code=>code===U.emptyCell?U.emptyShort:code;
const matrixSelection=new Map(),keywordSelection=new Set(),availabilitySelection=new Set();
let retainedFacetFocus=null,facetOutsideId=null;
const keywordPapers=new Map(),accessUsers=new Map();
for(const [pid,label] of Object.entries(D.paperLabels))for(const k of label.keywords){
 if(!keywordPapers.has(k))keywordPapers.set(k,new Set());
 keywordPapers.get(k).add(pid);
}
const termOptions=words=>'<div class="keywordOptions">'+words.map(k=>'<label><input type="checkbox" data-kw="'+esc(k)+'"><span>'+esc(k)+'</span><small></small></label>').join('')+'</div>';
// The keyword groups with a menu of their own; a term of such a menu is not offered among the keywords. Only terms a work carries are
// offered, a menu without one is not drawn.
const termMenus=D.keywordMenus.map(([name,words])=>({name,words:[...new Set(words)].filter(k=>keywordPapers.has(k))})).filter(menu=>menu.words.length);
const menuTerms=new Set(termMenus.flatMap(menu=>menu.words));
function matrixTable({columns,names}){
 const codes=Object.keys(names).filter(code=>!code.includes('+')); // a combined cell matches each of its codes
 return '<table><thead><tr><th scope="col"></th>'+codes.map(code=>'<th scope="col" title="'+esc(names[code])+'">'+esc(shortCode(code))+'</th>').join('')+'</tr></thead><tbody>'+columns.map(([column,name])=>'<tr><th scope="row">'+esc(name)+'</th>'+codes.map(code=>'<td><label><input type="checkbox" data-matrix-column="'+esc(column)+'" data-name="'+esc(name+' · '+names[code])+'" value="'+esc(code)+'"></label></td>').join('')+'</tr>').join('')+'</tbody></table>';
}
$('#keywordDrop').insertAdjacentHTML('beforebegin',matrices.map((matrix,i)=>'<details class="drop facetDrop matrixDrop" id="matrixDrop'+i+'"'+(D.papers.some(p=>isRated(matrix,p))?'':' hidden')+'><summary></summary><div class="popover facetMenu"><strong>'+esc(matrix.label)+'</strong><p>Pro Zeile genügt einer der markierten Nachweise.</p><div class="matrixChoices">'+matrixTable(matrix)+'</div>'+evidenceKeyMarkup(matrix)+'<div class="facetFoot"><span data-facet-result aria-live="polite"></span><button type="button">Zurücksetzen</button></div></div></details>').join(''));
$('#keywordDrop').insertAdjacentHTML('beforebegin',termMenus.map(({name,words},i)=>'<details class="drop facetDrop termDrop" id="termDrop'+i+'"><summary title="'+esc(name)+'"><span></span></summary><div class="popover facetMenu"><strong>'+esc(name)+'</strong><div class="termChoices" role="group" aria-label="'+esc(name)+'">'+termOptions(words)+'</div><div class="facetFoot"><span data-facet-result aria-live="polite"></span><button type="button">Zurücksetzen</button></div></div></details>').join(''));
for(const e of resourceEdges){
 if(!accessUsers.has(e.resourceId))accessUsers.set(e.resourceId,new Set());
 accessUsers.get(e.resourceId).add(e.workId);
}
const isAvailable=(pid,key)=>key==='noPdf'?lacksPdf(pid):D.availability[pid][key].some(l=>safeUrl(l.url)); // only links the page shows
const hasTerm=(pid,[word])=>keywordPapers.get(word).has(pid);
// The filter menus. Their ticks are entries `[key]`, in a matrix `[row, its ticked codes]`: `ticks` holds them, `options` are the keys
// of the menu (a Set or Map of ticks can serve several menus), `has` says whether a work carries an entry, and `all`, the menu's
// switch, whether every ticked entry must apply or one suffices. Between the menus every menu with a tick must fit.
const filterMenus=[
 {drop:'#tagDrop',name:'Methoden',options:Object.keys(methodNames).filter(tag=>D.papers.some(p=>p.tags.includes(tag))),ticks:S.tags,has:(pid,[tag])=>paperTags(pid).includes(tag),all:false},
 {drop:'#availabilityDrop',name:'Verfügbarkeit',options:[...$('#availabilityChoices').querySelectorAll('input')].map(input=>input.value).filter(key=>D.papers.some(p=>isAvailable(p.id,key))),ticks:availabilitySelection,has:(pid,[key])=>isAvailable(pid,key),all:false},
 ...matrices.map(({label,columns},i)=>({drop:'#matrixDrop'+i,name:label,options:columns.map(([column])=>column),ticks:matrixSelection,has:(pid,[column,codes])=>originalWorks[pid].matrix[column].split('+').some(code=>codes.has(code)),all:true})),
 ...termMenus.map(({name,words},i)=>({drop:'#termDrop'+i,name,options:words,ticks:keywordSelection,has:hasTerm,all:false})),
 {drop:'#keywordDrop',name:'Schlagwörter',options:[...keywordPapers.keys()].filter(word=>!menuTerms.has(word)),ticks:keywordSelection,has:hasTerm,all:false}
].map(menu=>({...menu,options:new Set(menu.options)}));
const [methodMenu,availabilityMenu]=filterMenus;
const facetEnabled=()=>matrixSelection.size>0||keywordSelection.size>0||availabilitySelection.size>0;
const chosenIn=({options,ticks})=>[...ticks.entries()].filter(([key])=>options.has(key));
// Whether a work fits a menu, or all of them; with `ticks` and `entry` as if that entry were ticked too. Its number then counts the works
// that carry it, whatever else is ticked in its row or, when one entry suffices, in its menu.
function menuFits(menu,pid,ticks,entry){
 let chosen=chosenIn(menu);
 if(ticks===menu.ticks&&menu.options.has(entry[0]))chosen=menu.all?[...chosen.filter(([key])=>key!==entry[0]),entry]:[entry];
 return !chosen.length||chosen[menu.all?'every':'some'](tick=>menu.has(pid,tick));
}
const paperFits=(pid,ticks=null,entry=null)=>Boolean(originalWorks[pid])&&filterMenus.every(menu=>menuFits(menu,pid,ticks,entry));
function tagMatches(pid,ticks=null,entry=null){ // a resource goes by its own methods; under another filter, or when all are required, by the works that use it
 if(!resourceById[pid])return paperFits(pid,ticks,entry);
 return facetEnabled()||methodMenu.all?[...(accessUsers.get(pid)||[])].some(id=>paperFits(id,ticks,entry)):menuFits(methodMenu,pid,ticks,entry);
}
function resetPaperFacets(){ // the switches stay as the reader set them
 for(const {ticks} of filterMenus)ticks.clear();
 $('#keywordQuery').value='';
}
function paintFacetControls(){
 const result=D.papers.filter(p=>paperFits(p.id));
 const message=result.length+' '+(result.length===1?'passende Arbeit':'passende Arbeiten');
 for(const menu of filterMenus){
  const {drop,name,ticks}=menu,box=$(drop),title=box.querySelector('summary'),chosen=chosenIn(menu).length;
  (title.querySelector('span')||title).textContent=chosen?name+' ('+chosen+')':name;title.classList.toggle('facetOn',!!chosen);
  box.querySelector('.facetFoot button').disabled=!chosen;
  for(const input of box.querySelectorAll('.ruleSwitch input'))input.checked=menu.all===(input.value==='all');
  for(const input of box.querySelectorAll('input[type=checkbox]')){
   const label=input.closest('label'),column=input.dataset.matrixColumn,entry=column?[column,new Set([input.value])]:[input.dataset.kw??input.value];
   const among=menu===methodMenu?entities:D.papers.filter(p=>menu.has(p.id,entry)); // the carriers first: a project can have hundreds of terms
   const n=among.filter(p=>tagMatches(p.id,ticks,entry)).length;
   input.checked=column?Boolean(ticks.get(column)?.has(input.value)):ticks.has(entry[0]);
   if(column){
    label.title=input.dataset.name+' · '+n+' '+(n===1?'Arbeit':'Arbeiten');
    label.classList.toggle('zero',!n);
    input.setAttribute('aria-label',label.title);
   }else{
    label.classList.toggle('chosen',input.checked);
    label.querySelector('small,.tagCount').textContent=n;
   }
  }
 }
 $('#tagTitle').title=S.tags.size?[...S.tags].join(', '):'Methoden auswählen';
 for(const el of document.querySelectorAll('[data-facet-result]'))el.textContent=message;
 const query=norm($('#keywordQuery').value.trim());
 for(const input of $('#keywordChoices').querySelectorAll('input'))input.closest('label').hidden=Boolean(query&&!norm(input.dataset.kw).includes(query)&&!input.checked);
 for(const group of $('#keywordChoices').querySelectorAll('fieldset'))group.hidden=!group.querySelector('label:not([hidden])');
 $('#noFacetMatches').hidden=Boolean(facetOutsideId)||!((S.tags.size||facetEnabled())&&!result.length);
}
function updatePaperFacets(removing=false){
 if($('#panel').classList.contains('archActive')){
  retainedArchPaper=removing?openPublication:null;
  paintFacetControls();renderArchitecture();return;
 }
 retainedFacetFocus=removing?S.sel:null;
 makeScene();
 if(!facetOutsideId)retainedFacetFocus=null;
 if(S.sel&&!scene.idSet.has(S.sel)){clearSelection();setHash(null,'')}
 S.hover=S.hoverEdge=null;
 if(S.edge&&!scene.edges.some(e=>e.id===S.edge))S.edge=null;
 paintFacetControls();paintNetwork();syncTopicTools();updateDetail();
}
function changeTick(ticks,key,on){ // of a list menu, there or by a chip on a work's card
 const menu=filterMenus.find(menu=>menu.ticks===ticks&&menu.options.has(key));if(!menu)return;
 if(on)ticks.add(key);else ticks.delete(key);
 updatePaperFacets(!on&&(menu.all||!chosenIn(menu).length)); // where one suffices, a tick less leaves fewer works unless it was the last
}
function ruleSwitch({drop,ticks}){
 const [any,all]=ticks===matrixSelection?['eine Zeile genügt','alle Zeilen nötig']:['eine genügt','alle nötig'];
 return '<div class="ruleSwitch" role="radiogroup" aria-label="Regel bei mehreren Häkchen">'+[['any',any],['all',all]].map(([value,text])=>'<label><input type="radio" name="rule-'+drop.slice(1)+'" value="'+value+'"><span>'+text+'</span></label>').join('')+'</div>';
}
function keepFacetMenuInPanel(){ // an open menu of a title far to the right would leave the panel
 const menu=document.querySelector('.toolbar .facetDrop[open] .facetMenu');
 if(!menu)return;
 menu.style.marginLeft='';
 const over=menu.getBoundingClientRect().right-$('#panel').getBoundingClientRect().right+8;
 if(over>0)menu.style.marginLeft=-over+'px';
}
function initPaperFacets(){
 // Only terms that a work carries are offered; a group without one is left out, and without any the menu is hidden.
 const offered=Object.entries(D.keywordGroups).map(([name,words])=>[name,words.filter(k=>keywordPapers.has(k)&&!menuTerms.has(k))]).filter(([,words])=>words.length);
 $('#keywordDrop').hidden=!offered.length;
 $('#keywordChoices').innerHTML=offered.map(([name,words])=>'<fieldset><legend>'+esc(name)+'</legend>'+termOptions(words)+'</fieldset>').join('');
 // The same holds for the methods and the availability choices; the note speaks of public links only.
 $('#tagDrop').hidden=!methodMenu.options.size;
 $('#tags .tagList').innerHTML=[...methodMenu.options].map(tag=>'<label title="'+esc(methodNames[tag])+'"><input type="checkbox" value="'+esc(tag)+'"><span>'+esc(tag)+' (<span class="tagCount"></span>)</span></label>').join('');
 for(const input of $('#availabilityChoices').querySelectorAll('input'))if(!availabilityMenu.options.has(input.value))input.closest('label').remove();
 $('#availabilityDrop').hidden=!availabilityMenu.options.size;
 $('#availabilityDrop .facetNote').hidden=!$('#availabilityChoices').querySelector('input:not([value=noPdf])');
 $('#keywordQuery').addEventListener('input',paintFacetControls);
 for(const menu of filterMenus){
  const box=$(menu.drop),{ticks,options}=menu;
  if(options.size>1)box.querySelector('strong').insertAdjacentHTML('afterend',ruleSwitch(menu));
  box.addEventListener('change',({target:{type,value,checked,dataset}})=>{
   if(type==='radio'){menu.all=value==='all';updatePaperFacets(!menu.all)}
   else if(dataset.matrixColumn){
    const column=dataset.matrixColumn,codes=ticks.get(column)||new Set();
    if(checked)codes.add(value);else codes.delete(value);
    if(codes.size)ticks.set(column,codes);else ticks.delete(column);
    updatePaperFacets(!checked&&!ticks.has(column)&&(menu.all||!chosenIn(menu).length));
   }else if(type==='checkbox')changeTick(ticks,dataset.kw??value,checked);
  });
  box.querySelector('.facetFoot button').onclick=()=>{
   for(const key of options)ticks.delete(key);
   if(box.id==='keywordDrop')$('#keywordQuery').value='';
   updatePaperFacets(true);
  };
 }
 $('#clearEmptyFacets').onclick=()=>{resetPaperFacets();updatePaperFacets(true)};
 const facetDrops=document.querySelectorAll('.toolbar .facetDrop');
 document.addEventListener('click',e=>{
  const chip=e.target.closest('.paperTermFilters button');
  if(chip){
   const method=chip.dataset.paperMethod,ticks=method?S.tags:keywordSelection,key=method||chip.dataset.paperKeyword;
   changeTick(ticks,key,!ticks.has(key));
   if(!chip.isConnected&&e.detail===0){
    const attr=method?'data-paper-method':'data-paper-keyword';
    for(const btn of document.querySelectorAll('#info ['+attr+']')){
     if(btn.getAttribute(attr)===chip.getAttribute(attr)){btn.focus({preventScroll:true});break}
    }
   }
  }
  for(const drop of facetDrops)if(!drop.contains(e.target))drop.open=false;
 });
 for(const drop of facetDrops)drop.addEventListener('toggle',()=>{
  if(drop.open){paintFacetControls();for(const other of document.querySelectorAll('.toolbar details.drop'))if(other!==drop)other.open=false;keepFacetMenuInPanel()}
 });
 if(typeof ResizeObserver!=='undefined'){
  const menuObserver=new ResizeObserver(keepFacetMenuInPanel); // a title that gains its count can move the menus or wrap the row
  for(const el of [$('#panel .toolbar'),...facetDrops])menuObserver.observe(el);
 }
 paintFacetControls();
}
function paperTerms(p,info){
 const seen=new Set();
 const key=text=>norm(text).trim().replace(/\s+/g,' ');
 const buttons=[];
 function add(label,fullLabel,method){
  const short=key(label),full=key(fullLabel);
  if(!short||seen.has(short)||seen.has(full))return;
  seen.add(short);seen.add(full);
  const selected=method?S.tags.has(label):keywordSelection.has(label);
  const attribute=method?'data-paper-method':'data-paper-keyword';
  const hint=method?'Methode filtern · '+methodNames[label]:'Schlagwort filtern · '+label;
  buttons.push('<button type="button" class="kwChip" '+attribute+'="'+esc(label)+'" aria-pressed="'+selected+'" title="'+esc(hint)+'">'+esc(label)+'</button>');
 }
 for(const tag of p.tags)add(tag,(methodNames[tag]||tag).split(' (')[0],true);
 for(const word of info.keywords)add(word,word,false);
 const specific=[];
 for(const term of info.specificTerms){
  const normalized=key(term);
  if(normalized&&!seen.has(normalized)){specific.push(term);seen.add(normalized)}
 }
 const filters=buttons.length?'<div class="paperKeywords paperTermFilters" role="group" aria-label="Methoden und Schlagwörter">'+buttons.join('')+'</div>':'';
 return filters+(specific.length?'<p class="paperSpecific">'+esc(specific.join(' · '))+'</p>':'');
}
function evidenceKeyMarkup({names}){
 return '<div class="evidenceKey">'+Object.entries(names).map(([code,label])=>'<span><b>'+esc(shortCode(code))+'</b> '+esc(label)+'</span>').join('')+'</div>';
}
function paperEvidenceBlock(id){
 const [first]=matrices.filter(matrix=>matrix.columns.length);
 if(!first)return ''; // a project without a matrix shows no rating line, as it hides the matrix filter
 const p=originalWorks[id],rated=matrices.filter(matrix=>isRated(matrix,p));
 if(!rated.length)return '<p class="noEvidence">'+esc(first.label+' · '+first.names[U.emptyCell])+'</p>';
 return rated.map(matrix=>matrixCard(matrix,p,matrix===rated.at(-1)?D.matrixScope?.[id]:'')).join(''); // the one scope stands below the last matrix
}
function matrixCard(matrix,p,scope){
 const cells=matrix.columns.map(([column,name])=>{
  const code=p.matrix[column],label=matrix.names[code];
  const tint=Object.hasOwn(matrix.codeColours,code)?matrix.codeColours[code]:null; // a code the project coloured: light and dark value, switched by the theme
  return '<div title="'+esc(label)+'"><dt>'+esc(name)+'</dt><dd><abbr title="'+esc(label)+'"'+(tint?' data-coloured style="--code-light:'+esc(tint.light)+';--code-dark:'+esc(tint.dark)+'"':'')+'>'+esc(shortCode(code))+'</abbr></dd></div>';
 }).join('');
 return '<section class="matrixCard" aria-label="'+esc(matrix.label)+'"><div class="matrixCaption">'+esc(matrix.label)+'</div><dl class="compactMatrix">'+cells+'</dl>'+(scope?'<p class="scopeNote">'+esc(scope)+'</p>':'')+'<details class="evidenceCodes"><summary>Kürzel erklären</summary>'+evidenceKeyMarkup(matrix)+'</details></section>';
}
// Evidence status: the map stays unmarked; the details list every item with its status and locators,
// and the legend filter dims what does not match. Missing is counted apart from unverified.
const checkStates=['all','verified','unverified','missing'];
const checkSet=statuses=>new Set(statuses.filter(Boolean));
// Every evidence item by its id `<owner>/<path>`, the `item` of each relation, idea, use and resource connection row.
const checkItems=new Map(Object.entries(D.evidence).flatMap(([owner,items])=>items.map(i=>[owner+'/'+i.path,i])));
const statusOf=x=>checkItems.get(x?.item)?.status;
function checkFits(set){
 if(S.check==='all')return true;
 if(!set.size)return false;
 return S.check==='verified'?!set.has('unverified')&&!set.has('missing'):set.has(S.check);
}
const nodeStatusCache=new Map();
function nodeChecks(id){
 if(!nodeStatusCache.has(id))nodeStatusCache.set(id,checkSet((D.evidence[id]||[]).map(i=>i.status)));
 return checkFits(nodeStatusCache.get(id));
}
function edgeChecks(e){
 let rows=[];
 if(e.resourceId)rows=e.references;
 else if(e.t==='belongs')rows=e.sources||e.variants.map(id=>ideas[id]);
 else if(e.t!=='task'){const pair=e.pair||literaturePairs.get(pairKey(e.a,e.b));rows=pair?paperPairEvidence(pair):[e]}
 return checkFits(checkSet(rows.map(statusOf)));
}
function checkCounts(){
 const counts={verified:0,unverified:0,missing:0};
 for(const items of Object.values(D.evidence))for(const i of items)counts[i.status]++;
 return counts;
}
const statusChip=s=>'<span class="checkChip" data-status="'+esc(s)+'">'+esc(U.check.status[s])+'</span>';
// Page, place and quote of every locator of an item; the "no quote" label (`noQuote`) where a quote it needs is missing. Its
// further passages follow collapsed; one the code did not find in the PDF text carries the `unverified` chip.
const locatorPlace=l=>[l.page?U.check.page+' '+l.page:'',l.place||''].filter(Boolean).map(esc).join(' · ');
function checkLocators(i){
 const none=' <span class="checkNote">'+esc(U.check.noQuote)+'</span>';
 const rows=i.locators.map(l=>'<div class="checkLocator">'+locatorPlace(l)+(l.quote?' <q>'+esc(l.quote)+'</q>':i.status==='verified'?'':none)+'</div>').join('');
 const further=i.supporting||[];
 const more=further.length?'<details class="moreLocators"><summary>'+esc(further.length===1?U.check.furtherOne:U.check.furtherMany.replace('{n}',further.length))+'</summary>'+
  further.map(l=>'<div class="checkLocator">'+locatorPlace(l)+' <q>'+esc(l.quote)+'</q>'+(l.status==='verified'||l.status==='verified_normalized'?'':' '+statusChip('unverified'))+'</div>').join('')+'</details>':'';
 return (rows||(i.status==='verified'?'':'<div class="checkLocator">'+none+'</div>'))+more;
}
// The status and locators of the evidence item of a shown connection.
function checkProof(x){
 const i=checkItems.get(x?.item);
 return i?'<div class="checkProof" data-check-item="'+esc(x.item)+'" data-status="'+esc(i.status)+'">'+statusChip(i.status)+checkLocators(i)+'</div>':'';
}
function statusPanel(id){
 const p=originalWorks[id],items=D.evidence[id]||[];
 if(!p&&!items.length)return '';
 const counts={verified:0,unverified:0,missing:0};
 for(const i of items)counts[i.status]++;
 const summary='<p class="checkSummary">'+checkStates.slice(1).map(k=>'<span data-check-count="'+k+'">'+esc(U.check[k])+' '+counts[k]+'</span>').join(' · ')+'</p>';
 const values=p?[[U.check.area,p.area],[U.check.contribution,p.contribution],[U.check.method,p.method]].filter(([,v])=>v).map(([k,v])=>'<span>'+esc(k)+': '+esc(v)+'</span>').join(' · '):'';
 const bundle=p?(values?'<p class="checkBundle" data-check-classification><b>'+esc(U.check.classification)+'</b> '+values+'</p>':'')+
  (p.bibliographyFound?'':'<p class="checkBundle" data-check-bibliography="not-found"><b>'+esc(U.check.bibliography)+'</b> <span class="checkNote">'+esc(U.check.notFound)+'</span></p>'):'';
 const rows=items.map(i=>'<li data-check-item="'+esc(id+'/'+i.path)+'" data-status="'+esc(i.status)+'">'+statusChip(i.status)+' <b>'+esc(i.label)+'</b>'+
  (i.text&&i.text!==i.label?' <span class="checkText">'+esc(i.text)+'</span>':'')+checkLocators(i)+'</li>').join('');
 return '<details class="checkPanel" data-check-panel'+branchAttributes('check/'+id,false)+'><summary>'+esc(U.check.title)+' '+statusChip(counts.missing?'missing':counts.unverified?'unverified':'verified')+'</summary>'+
  summary+(items.length?'<p class="checkNote" data-check-meaning>'+esc(U.check.meaning)+'</p>':'')+bundle+(rows?'<ul class="checkItems">'+rows+'</ul>':'')+'</details>';
}

function groupPaperCount(g){return [...g.allPapers].filter(id=>tagMatches(id)).length}
function activeTopicItems(topic){
 const kept=new Map();
 for(const [gid,allItems] of topic.gids){
  const items=[...allItems].filter(item=>tagMatches(ideas[item].paperId));
  const extraUsers=(componentUsesByGroup.get(gid)||[]).some(e=>tagMatches(e.a));
  if(items.length||extraUsers)kept.set(gid,items);
 }
 return kept;
}
const methodGroups=new Map(D.methodGroups.map(group=>[group.id,group]));
const methodPaths=D.methodPaths;
const methodGroupEdges=[],methodEdgeMap=new Map();
for(const [tid,paths] of Object.entries(methodPaths)){
 for(const suffix of paths){
  const path=[tid,...suffix],component=path[path.length-1];
  for(let i=1;i<path.length;i++){
   const a=path[i-1],b=path[i],key=a+'-'+b;
   if(!methodEdgeMap.has(key)){
    const edge={id:'X-'+key,a,b,t:'task',guideItems:new Map()};
    methodEdgeMap.set(key,edge);methodGroupEdges.push(edge);
   }
   const gids=methodEdgeMap.get(key).guideItems;
   if(!gids.has(tid))gids.set(tid,new Set());
   gids.get(tid).add(component);
  }
 }
}
function activeMethodPaths(){
 const nodes=new Set(),edges=new Set();
 for(const [tid,paths] of Object.entries(methodPaths)){
  const members=activeTopicItems(topics.get(tid));
  for(const trail of paths){
   if(!members.has(trail[trail.length-1]))continue;
   let prior=tid;nodes.add(prior);
   for(const next of trail){
    nodes.add(next);edges.add(methodEdgeMap.get(prior+'-'+next));prior=next;
   }
  }
 }
 return {nodes,edges};
}
function addGuideLayer(vs,edges){
 const active=activeMethodPaths();
 for(const id of active.nodes){
  if(topics.has(id)&&S.nodeKinds.has('topic')||methodGroups.has(id)&&S.nodeKinds.has('methodGroup'))vs.add(id);
 }
 if(S.types.has('task'))for(const e of active.edges)if(vs.has(e.a)&&vs.has(e.b))edges.push(e);
}
function methodTrail(tid,path){
 return [tid,...path].map(id=>nodeButton(id)).join(' <span aria-hidden="true">›</span> ');
}
function groupGuideLinks(gid){
 const trails=[];
 for(const [tid,paths] of Object.entries(methodPaths)){
  for(const path of paths)if(path[path.length-1]===gid)trails.push('<div class="branchTrail">'+methodTrail(tid,path.slice(0,-1))+'</div>');
 }
 if(!trails.length)return '';
 return '<div class="topicLinks"><strong>Methodische Einordnung</strong><div>'+trails.join('')+'</div></div>';
}
function guideGroupsSummary(tid){
 const seen=activeMethodPaths().nodes;
 const ids=[...new Set(methodPaths[tid].map(p=>p[0]))].filter(id=>seen.has(id)&&scene.idSet.has(id));
 return ids.length?'<p class="methodJumpList"><strong>Methodengruppen</strong> '+ids.map(nodeButton).join(' · ')+'</p>':'';
}
function methodGroupInfo(g){
 const visible=activeMethodPaths().edges;
 const parents=[],children=[];
 for(const e of visible){
  if(e.a===g.id&&scene.idSet.has(e.b))children.push(e.b);
  if(e.b===g.id&&scene.idSet.has(e.a))parents.push(e.a);
 }
 const parts=(name,ids)=>ids.length?'<div class="methodMembers"><h3>'+name+'</h3><ul>'+ids.map(id=>'<li>'+nodeButton(id)+'</li>').join('')+'</ul></div>':'';
 return '<section class="infobox" data-method-group="'+esc(g.id)+'"><div class="topicCategory">Methodengruppe</div><h2>'+esc(g.name)+'</h2><p class="methodExplanation">'+esc(g.description)+'</p>'+radialCoverage(g.id)+
  parts('Zugeordnet zu',parents)+parts('Untergruppen',children.filter(id=>methodGroups.has(id)))+parts('Bausteine',children.filter(id=>groups.has(id)))+'</section>';
}
function methodGroupProof(e){
 const child=methodGroups.get(e.b);
 const description=child?.description||D.methodDescriptions[e.b];
 const proof=new Set();
 for(const [tid,gids] of e.guideItems)for(const gid of gids)for(const bid of topics.get(tid).gids.get(gid)||[]){
  if(tagMatches(ideas[bid].paperId))proof.add(bid);
 }
 const works=new Map();
 for(const bid of proof){
  const idea=ideas[bid],p=papers[idea.paperId];
  if(!works.has(p.id))works.set(p.id,[]);
  works.get(p.id).push(idea);
 }
 const list=[...works.keys()].sort(orderPapers).map(id=>{
  const p=papers[id],examples=works.get(id),links=new Set(examples.map(originalNote));
  return '<li>'+nodeButton(id)+' '+[...links].join(' · ')+'</li>';
 });
 return '<p>'+esc(description)+'</p>'+(list.length?'<details class="methodEvidence"><summary>Belegte Umsetzungen ('+list.length+')</summary><ul>'+list.join('')+'</ul></details>':'');
}
function renderBranchRows(tid,records,renderRow,cols){
 const available=new Map(records.map(r=>[r.gid,r]));
 const grouped=new Map();
 for(const path of methodPaths[tid]){
  const cid=path[path.length-1];if(!available.has(cid))continue;
  const trail=path.slice(0,-1),k=trail.join('/');
  if(!grouped.has(k))grouped.set(k,{trail,rows:[]});
  grouped.get(k).rows.push(available.get(cid));
 }
 return [...grouped.values()].map(g=>'<tr class="methodBranch"><th scope="row" colspan="'+cols+'">'+g.trail.map(nodeButton).join(' › ')+'</th></tr>'+g.rows.map(renderRow).join('')).join('');
}

const incoming=new Map(); // work -> the works that build on it, compare with it or cite it: they size its disc
for(const {base,transfers} of literaturePairs.values()){const {b}=base||transfers[0];incoming.set(b,(incoming.get(b)||0)+1)}
function paperStatus(id){return resourceById[id]?.kind || (S.paperColorMode==='tier'?tierKeyOf(id):publicationYearKey(papers[id].year))}
const paperR=id=>Math.min(12,8+Math.sqrt(incoming.get(id)||0)*.9); // grows from the first one, up to 20
const rad=id=>methodGroups.has(id)?13:topics.has(id)?15:(papers[id]?paperR(id):8.5);
function node(id){const pos=coordinates.get(id);return {id,x:pos.x,y:pos.y,r:rad(id)}}
let scene={ids:[],edges:[],nodes:[],wires:[],idSet:new Set()},paintRaf=0;
// Keep an unisolated copy of the active, filtered scene. Incident links determine
// membership; the induced subgraph keeps documented links among the neighbours.
// The filtered (unisolated) network is the source for cluster isolation and breadth-first neighbourhoods.
let focusBase={ids:[],idSet:new Set(),edges:[]};
let localPositionKey=null,localPositions=null,localPaths=new Map();
let clusterScope='',localDepth=1;
function overviewCoordinates(){return getMapCoordinates()}
function exitLocalView(){
 if(S.localMode&&compactReturnCamera&&S.fit){
  S.cam={x:compactReturnCamera.x,y:compactReturnCamera.y};
  S.cameraScale=compactReturnCamera.scale;S.zoom=nativeZoom()*S.cameraScale;
 }
 compactReturnCamera=null;
 S.localMode=false;S.localCompact=false;S.localAnchor=null;
 localPositions=null;localPaths=new Map();localPositionKey=null;coordinates=overviewCoordinates();
}
function relationRank(type){
 const order=relationOrder;
 const i=order.indexOf(type);return i===-1?order.length:i;
}
function neighbourhood(anchor,edges,limit){
 const adj=new Map();
 function add(id,to,e){if(!adj.has(id))adj.set(id,[]);adj.get(id).push({to,e})}
 for(const e of edges){add(e.a,e.b,e);add(e.b,e.a,e)}
 const paths=new Map([[anchor,{d:0,t:'',parent:''}]]),queue=[anchor];
 for(let i=0;i<queue.length;i++){
  const from=queue[i],d=paths.get(from).d+1;
  if(d>limit)continue;
  for(const {to,e} of adj.get(from)||[]){
   const prev=paths.get(to);
   if(!prev){paths.set(to,{d,t:e.t,parent:from});queue.push(to)}
   else if(prev.d===d&&(relationRank(e.t)<relationRank(prev.t)||(e.t===prev.t&&from<prev.parent))){
    // Use the last edge on a shortest path to group neighbours reproducibly.
    paths.set(to,{d,t:e.t,parent:from});
   }
  }
 }
 return paths;
}
// Graph and detail use the same breadth-first result. Camera redraws often rebuild
// array wrappers, so compare actual edge identities and roles before traversing.
let fullNeighbourhood={anchor:null,edges:[],paths:new Map(),maximum:0};
function radiusProfile(anchor,edges){
 if(!anchor)return {anchor:null,edges:[],paths:new Map(),maximum:0};
 if(fullNeighbourhood.anchor===anchor&&fullNeighbourhood.edges.length===edges.length&&
    edges.every((e,i)=>{
     const old=fullNeighbourhood.edges[i];
     return old===e||(old.id===e.id&&old.t===e.t&&old.a===e.a&&old.b===e.b);
    }))return fullNeighbourhood;
 const paths=neighbourhood(anchor,edges,Infinity);
 let maximum=0;
 for(const row of paths.values())maximum=Math.max(maximum,row.d);
 fullNeighbourhood={anchor,edges,paths,maximum};
 return fullNeighbourhood;
}
let displayedProfile=null;
function scopedRadius(anchor,ids,edges){
 if(!anchor||!ids.has(anchor))return null;
 return radiusProfile(anchor,edges);
}

function finishLocalScene(ids,edges){
 focusBase={ids:[...ids],idSet:ids,edges};
 coordinates=overviewCoordinates();
 if(clusterScope){
  ids=new Set([...ids].filter(id=>clusterOf(id)===clusterScope));
  edges=edges.filter(e=>ids.has(e.a)&&ids.has(e.b));
 }
 const radiusAnchor=S.sel||S.localAnchor;
 displayedProfile=scopedRadius(radiusAnchor,ids,edges);
 if(displayedProfile&&displayedProfile.maximum>0&&localDepth>displayedProfile.maximum&&!legendPeek){
  localDepth=displayedProfile.maximum;
 }
 if(S.localMode){
  const anchor=radiusAnchor;
  if(!anchor||!ids.has(anchor)){exitLocalView()}
  else{
   S.localAnchor=anchor;
   localPaths=new Map([...displayedProfile.paths].filter(([,p])=>p.d<=localDepth));
   ids=new Set(localPaths.keys());
   edges=edges.filter(e=>ids.has(e.a)&&ids.has(e.b));
   if(S.localCompact){
    const key=[anchor,...[...localPaths].map(([id,p])=>id+'/'+p.d+'/'+p.t+'/'+p.parent)].join('|');
    if(localPositionKey!==key){
     localPositions=compactThemeMap(anchor,localPaths,overviewCoordinates(),edges);
     localPositionKey=key;
    }
    coordinates=localPositions;
   }
  }
 }
 scene.ids=[...ids];scene.idSet=ids;scene.nodes=scene.ids.map(node);scene.edges=edges;
}
function syncLocalControls(){

 const active=Boolean(S.localMode),chosen=Boolean(S.sel||S.localAnchor);
 const ctl=$('#localMode'),compact=$('#localCompact'),depth=$('#localDepth');
 ctl.disabled=!chosen;compact.disabled=!active;depth.disabled=!chosen;
 ctl.setAttribute('aria-pressed',String(active));compact.setAttribute('aria-pressed',String(Boolean(active&&S.localCompact)));
 const maximum=chosen&&displayedProfile?displayedProfile.maximum:0;
 const shown=chosen?Math.min(localDepth,maximum):1;
 depth.min=maximum||!chosen?'1':'0';depth.max=String(maximum||(!chosen?1:0));
 depth.value=String(shown);depth.disabled=!chosen||!maximum;
 depth.title=chosen?('Verbindungsschritte · erreichbar bis '+maximum):'Zuerst einen Knoten wählen';
 $('#localDepthLess').disabled=!chosen||shown<=1;
 $('#localDepthMore').disabled=!chosen||shown>=maximum;
 $('#panel').classList.toggle('localCompact',Boolean(active&&S.localCompact));
 showNeighborEllipse(active&&S.localCompact?S.localAnchor:null,active&&S.localCompact?coordinates:null);
}
function frameLocalNodes(maxScale){
 if(!scene.nodes.length)return;
 const reference=S.fit;
 fitBounds();
 const local=S.fit;
 if(S.localMode&&S.localCompact&&localPositions&&S.localAnchor){
  const p=localPositions.get(S.localAnchor);if(p){
   const v=viewport(),nw=local.w+2*Math.abs(local.x-p.x),nh=local.h+2*Math.abs(local.y-p.y);
   local.w=Math.max(nw,nh*v.w/v.h);local.h=local.w*v.h/v.w;local.x=p.x;local.y=p.y;
  }
 }
 if(reference)S.fit=reference;
 cameraTo(nativeZoom()*Math.min(maxScale,viewport().w/local.w),local.x,local.y);
}
function updateLocalView(frame){
 S.hover=S.hoverEdge=null;makeScene();
 if(frame)frameLocalNodes(1);
 paintNetwork();updateDetail();
}
let compactReturnCamera=null;
function beginLocalView(anchor){
 if(!S.localMode){
  compactReturnCamera=S.cam?{x:S.cam.x,y:S.cam.y,scale:physicalScale()}:null;
  S.localCompact=true;localPositionKey=null;
 }
 S.localMode=true;S.localAnchor=anchor;
}
function toggleLocalMode(){
 if(S.localMode){exitLocalView();updateLocalView(false)}
 else if(S.sel){beginLocalView(S.sel);updateLocalView(true)}
}
function toggleLocalCompact(){
 if(!S.localMode)return;
 S.localCompact=!S.localCompact;localPositionKey=null;
 updateLocalView(true);
}
function commitLocalDepth(request){
 const input=$('#localDepth'),anchor=S.sel||S.localAnchor;
 const max=displayedProfile&&displayedProfile.anchor===anchor?displayedProfile.maximum:0;
 if(!anchor||!max||!Number.isFinite(request)){
  syncLocalControls();return;
 }
 const value=Math.max(1,Math.min(max,Math.trunc(request)));
 if(S.localMode&&value===localDepth){input.value=String(value);return}
 localDepth=value;beginLocalView(anchor);
 updateLocalView(true);
}
function changeLocalDepth(){
 const input=$('#localDepth');
 if(input.value.trim()!=='')commitLocalDepth(input.valueAsNumber);
 else syncLocalControls();
}
function initDepthInput(){
 const field=$('#localDepth');
 field.onchange=changeLocalDepth;
 field.onkeydown=e=>{
  if(e.key==='Enter'){e.preventDefault();changeLocalDepth()}
  if(e.key==='ArrowUp'||e.key==='ArrowDown'){
   e.preventDefault();commitLocalDepth(Number(field.value)+(e.key==='ArrowUp'?1:-1));
  }
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();syncLocalControls();field.blur()}
 };
 $('#localDepthLess').onclick=()=>commitLocalDepth(Number(field.value)-1);
 $('#localDepthMore').onclick=()=>commitLocalDepth(Number(field.value)+1);
}

function releaseToNetwork(event){
 if(!networkCarry&&!clusterScope&&!S.localMode&&!S.sel&&!S.edge&&!S.hover&&!S.hoverEdge)return;
 const previous=S.sel;
 clusterScope='';clearSelection();
 dismissedNode=previous;
 if(event&&Number.isFinite(event.clientX))suppressHoverAt={x:event.clientX,y:event.clientY};
 setHash(null,'');paintNetwork();updateDetail();
}

function makeFilteredScene(){
 
 const selectedPapers=entities.filter(p=>tagMatches(p.id));
 const vs=new Set(selectedPapers.filter(p=>S.nodeKinds.has(paperStatus(p.id))).map(p=>p.id));
 if(S.nodeKinds.has('approach')){
  for(const p of selectedPapers){
   for(const g of byPaperGroups.get(p.id)||[])vs.add(g);
   for(const g of additionalGroupsByPaper.get(p.id)||[])vs.add(g);
  }
 }
 const edges=[];addGuideLayer(vs,edges);
 for(const pair of literaturePairs.values()){
  const x=visiblePaperRelation(pair);
  if(x&&S.types.has(x.t)&&vs.has(x.a)&&vs.has(x.b))edges.push({...x,pair});
 }
 for(const e of resourceEdges)if(S.types.has(e.t)&&vs.has(e.a)&&vs.has(e.b))edges.push(e);
 if(S.types.has('belongs'))for(const x of membership)if(vs.has(x.a)&&vs.has(x.b))edges.push(x);
 if(S.types.has('belongs'))for(const e of componentEdges)if(vs.has(e.a)&&vs.has(e.b))edges.push(e);
 // A selected block, question or method group that no link reaches is drawn while no filter applies.
 if(S.sel&&!papers[S.sel]&&!registerDegree.has(S.sel)&&S.nodeKinds.has(legendKindOf(S.sel))&&!S.tags.size&&!facetEnabled())vs.add(S.sel);
 facetOutsideId=null;
 if(retainedFacetFocus&&retainedFacetFocus===S.sel&&!vs.has(S.sel)&&
    S.nodeKinds.has(legendKindOf(S.sel))&&(!clusterScope||clusterOf(S.sel)===clusterScope)){
  facetOutsideId=S.sel;
  vs.add(S.sel);
 }
 finishLocalScene(vs,edges);
}
function citeName(p){return p.cite.split(/[,(]/)[0].trim()+' '+(p.year||'o. J.')}
function shortTitle(id){const p=papers[id];return p?D.paperLabels[id]?.title||p.shortMethod||citeName(p):ideas[id]?ideas[id].name:(topics.get(id)||methodGroups.get(id)||groups.get(id)).name}
function longName(id){if(resourceById[id])return resourceById[id].resource;const p=papers[id];return p?(D.paperLabels[id]?.title||p.shortMethod||p.title)+' · '+p.cite:ideas[id]?ideas[id].name+' · '+papers[ideas[id].paperId].cite:(topics.get(id)||methodGroups.get(id)||groups.get(id)).name}
function sentence(e){return longName(e.a)+' '+edgePhrase(e)+' '+longName(e.b)}
function ref(url,label){return safeUrl(url)?'<a href="'+esc(safeUrl(url))+'" target="_blank" rel="noopener">'+esc(label)+' ↗</a>':''}
function btn(label,cmd,id,cls=''){return '<button class="'+cls+'" data-cmd="'+cmd+'" data-val="'+esc(id)+'">'+esc(label)+'</button>'}
function nodeButton(id){if(resourceById[id])return btn(longName(id),'resource',id,'byAuthor');return btn(longName(id),papers[id]?'paper':topics.has(id)?'topic':'approach',id,'byAuthor')}
function paperLocation(p,anchor,role,way){
 const hasFile=Boolean(p.pdf),page=hasFile&&anchor&&Number.isInteger(anchor.pg)&&anchor.pg>0?anchor.pg:null;
 const url=hasFile?p.pdf+(page?'#page='+page:''):p.web;
 const where=page?'PDF · Seite '+page:(hasFile?'PDF':'Publikationsseite');
 const description=anchor&&anchor.label||(!hasFile?'Volltext über den Verlag':(way==='from'?'Keine gesicherte Textstelle im Haupttext':'Keine spezifische Originalstelle zugeordnet'));
 return '<div class="paperLocation" data-side="'+way+'"><span class="locRole">'+esc(role)+'</span>'+ref(url,p.cite+' · '+where)+'<span class="locLabel">'+esc(description)+'</span></div>';
}
function dualSources(e){
 return '<div class="dualSources">'+paperLocation(papers[e.a],e.citingAnchor,'Bezugnehmende Arbeit','from')+paperLocation(papers[e.b],e.sourceAnchor,e.evidenceRole==='inherit'?'Vorlage des Bausteins':'Bezugsarbeit','to')+'</div>';
}
function originalNote(i){
 const p=papers[i.paperId],m=/PDF-S\.\s*(\d+)/i.exec(i.paperSpot||''),pg=m?Number(m[1]):Number(i.paperPage)||null;
 if(i.target.kind==='pdf'&&pg)return ref(i.target.url.split('#')[0]+'#page='+pg,'PDF · Seite '+pg);
 const resource=ref(i.target.url,i.target.label||'Originalquelle');
 return pg&&p.pdf?resource+' '+ref(p.pdf+'#page='+pg,'Begleitpaper · PDF · Seite '+pg):resource;
}
function variantRow(i,active){
 const p=papers[i.paperId];
 return '<div class="variant '+(active?'selected':'')+'"><div>'+btn(p.cite,'paper',p.id,'byAuthor')+'<span>'+esc(i.name)+'</span></div><div>'+esc(i.how)+'<div class="muted">'+esc(i.paperSpot)+'</div></div><div>'+originalNote(i)+'</div></div>';
}
const linkNames={code:'Code',data:'Datensatz',weights:'Gewichte',docs:'Dokumentation',list:'Literaturliste'};
const linkText=l=>Object.hasOwn(linkNames,l.kind)?linkNames[l.kind]:l.label;
// The links of one card as one markup per group: an address shows once, in the first group that has it. A link is named by its
// kind, else by its stored label; the label is the hover text and tells links of the same name apart, then the end of the address.
function cardLinks(groups){
 const seen=new Set();
 const shown=groups.map(links=>links.filter(l=>{
  const url=safeUrl(l.url),address=url&&new URL(url,document.baseURI).href;
  if(!url||seen.has(address))return false;
  seen.add(address);return true;
 }));
 const apart=(name,more)=>{const all=shown.flat().map(name);return l=>{const own=name(l);return all.filter(n=>n===own).length>1&&more(l)!==own?own+' · '+more(l):own}};
 const nameOf=apart(apart(linkText,l=>l.label),l=>new URL(l.url,document.baseURI).pathname.split('/').filter(Boolean).pop()||new URL(l.url,document.baseURI).host);
 return shown.map(links=>links.map(l=>{
  const name=nameOf(l);
  return '<a href="'+esc(safeUrl(l.url))+'" target="_blank" rel="noopener" title="'+esc(l.label)+'">'+esc(name)+' ↗</a>';
 }).join(''));
}
const accessLinks=markup=>markup?'<div class="accessLinks">'+markup+'</div>':'';
function resourceShelf(entries,links){
 if(!entries.length)return '';
 return '<section class="associatedResources"><h3>Ressourcen zu dieser Arbeit</h3>'+entries.map((r,i)=>
  '<div class="associatedResource" data-associated-resource="'+esc(r.id)+'"><div class="resourceTitle">'+resourceIcon(r.kind)+btn(r.resource,'resource',r.id,'byAuthor')+'<span>'+esc(resourceTypes[r.kind].single)+'</span></div>'+accessLinks(links[i])+'</div>'
 ).join('')+'</section>';
}
function resourceInfo(r){
 const links=accessLinks(cardLinks([r.links])[0]),who=esc(resourceOrigin(r));
 return '<section class="infobox resourceCard" data-resource="'+esc(r.id)+'"><div class="resourceType">'+resourceIcon(r.kind)+esc(resourceTypes[r.kind].single)+(who?' · '+who:'')+'</div><h2>'+esc(r.resource)+'</h2><p>'+esc(r.description)+'</p>'+links+(r.accessNote?'<p class="accessHint">'+esc(r.accessNote)+'</p>':'')+statusPanel(r.id)+'</section>';
}
function resourceEvidence(e){
 const p=papers[e.workId],r=resourceById[e.resourceId];
 const rows=e.references.map(note=>{
  const pg=Number(note.pg),anchor=p.pdf&&Number.isInteger(pg)&&pg>0?p.pdf+'#page='+pg:p.pdf||p.web;
  const caption=p.pdf?(pg>0?'Publikation · PDF · Seite '+pg:'Publikation · PDF'):'Publikationsseite';
  const url=/^https?:\/\//i.test(note.origin||'')&&note.origin!==p.web&&!r.links.some(l=>l.url===note.origin)?note.origin:'';
  return '<div class="resourceEvidenceText">'+(note.detail?'<p>'+esc(note.detail)+'</p>':'')+checkProof(note)+
   '<div class="paperAccess">'+ref(anchor,caption)+(url?' '+ref(url,'Quellenbeleg'):'')+'</div></div>';
 }).join('');
 return '<div class="resourceEvidence">'+rows+accessLinks(cardLinks([r.links])[0])+'</div>';
}

function paperInfo(p){
 if(resourceById[p.id])return resourceInfo(resourceById[p.id]);
 const info=D.paperLabels[p.id],access=D.availability[p.id];
 const resources=[...new Set(resourceEdges.filter(e=>e.workId===p.id).map(e=>resourceById[e.resourceId]))];
 const own=[{label:'PDF',url:p.pdf},{label:'Publikationsseite',url:p.web},...['code','weights'].flatMap(kind=>access[kind].map(l=>({kind,...l})))];
 const [primary,...shelf]=cardLinks([own,...resources.map(r=>r.links),GRAPH.webAccess[p.id]||[]]),extra=shelf.pop();
 return '<section class="infobox"><h2>'+esc(info.title)+'</h2><p class="paperCitation">'+esc(p.cite)+' · '+esc(p.title)+dateLabel(p)+'</p>'+
  (primary?'<div class="links primaryAccess" aria-label="Zugänge zur Arbeit">'+primary+'</div>':'')+
  '<p class="paperSummary">'+esc(info.description)+'</p>'+
  (info.result?'<p><b>Ergebnis</b> · '+esc(info.result)+'</p>':'')+
  (info.limit?'<p><b>Geltungsbereich</b> · '+esc(info.limit)+'</p>':'')+
  paperTerms(p,info)+
  paperEvidenceBlock(p.id)+statusPanel(p.id)+
  (extra?'<div class="links">'+extra+'</div>':'')+
  (access.note?'<p class="accessAssessment">'+esc(access.note)+'</p>':'')+resourceShelf(resources,shelf)+'</section>';
}

function dateKey(id){
 const record=papers[id];
 return record?.dateKey??((Number(record?.year)||0)*10000);
}
function orderPapers(a,b){
 if(a===b)return 0;
 const difference=dateKey(b)-dateKey(a);
 if(difference)return difference;
 if(originalWorks[a]&&originalWorks[b])return originalWorks[a].dateRank-originalWorks[b].dateRank;
 return String(papers[a]?.cite||a||'').localeCompare(String(papers[b]?.cite||b||''),'de');
}
function dateLabel(p){
 const parts=(p.publicationDate||'').split('-');
 if(parts.length<2)return '';
 const date=parts.slice().reverse().join('.');
 return '<small class="publicationDate">Publikationsdatum <time datetime="'+esc(p.publicationDate)+'">'+esc(date)+'</time></small>';
}

function componentUseRow(edge,showAuthor=false){
 const p=papers[edge.a],who=showAuthor?btn(p.cite,'paper',p.id,'byAuthor'):'';
 return edge.sources.map(use=>{
  const url=p.pdf&&use.pg?p.pdf+'#page='+use.pg:p.pdf||p.web;
  const caption=p.pdf?(use.pg?'PDF · Seite '+use.pg:'PDF'):'Publikationsseite';
  return '<div class="useRow"><div>'+who+'<span class="useRole">Methodisch verwendet</span></div><div>'+esc(use.how)+'<div class="muted">'+esc(use.label)+'</div>'+checkProof(use)+'</div><div>'+ref(url,caption)+'</div></div>';
 }).join('');
}
// Index source passages separately from the diagram: multiple passages can
// document the same paper–component pair represented by one arrow.
const componentSourceRows=new Map();
function addMethodPassage(gid,pid,passage){
 if(!componentSourceRows.has(gid))componentSourceRows.set(gid,new Map());
 const works=componentSourceRows.get(gid);
 if(!works.has(pid))works.set(pid,[]);
 works.get(pid).push(passage);
}
for(const group of groups.values()){
 for(const id of group.ids){
  const variant=ideas[id];
  addMethodPassage(group.id,variant.paperId,{variant});
 }
}
for(const use of D.componentUses){
 addMethodPassage(use.block,use.paper,{use});
}
function visibleMethodWorks(){
 const map=new Map();
 for(const edge of scene.edges){
  if(!originalWorks[edge.a]||!groups.has(edge.b))continue;
  if(!map.has(edge.b))map.set(edge.b,new Set());
  map.get(edge.b).add(edge.a);
 }
 return map;
}
function relatedPaperButton(id){
 const label=D.paperLabels[id],paper=originalWorks[id];
 return '<button type="button" class="byAuthor guidePaper" data-cmd="paper" data-val="'+esc(id)+'" title="'+esc(paper.title)+'"><b>'+esc(label.title)+'</b><small>'+esc(paper.cite)+'</small></button>';
}
function workPassage(paper,entry){
 const v=entry.variant,u=entry.use;
 const title=v?v.name:'',body=v?v.how:u.how;
 const citation=v?v.paperSpot:u.label;
 // For a PDF, the human-checked printed location gives the exact first page
 // of the passage and can differ from the older, general paperPage anchor.
 const locator=v&&v.target.kind==='pdf'?/^PDF-S\.\s*(\d+)([–-]\d+)?(?:\s*·\s*)?/.exec(citation):null;
 const note=locator?citation.slice(locator[0].length):citation;
 const url=u&&(paper.pdf&&u.pg?paper.pdf+'#page='+u.pg:paper.pdf||paper.web);
 const links=locator?ref(v.target.url.split('#')[0]+'#page='+locator[1],'PDF · Seite '+locator[1]+(locator[2]||'')):
  v?originalNote(v):ref(url,paper.pdf?(u.pg?'PDF · Seite '+u.pg:'PDF'):'Publikationsseite');
 return '<div class="workPassage"'+(v?' data-work-variant="'+esc(v.id)+'"':' data-work-usage')+'>'+
  (title?'<div class="workPassageName">'+esc(title)+'</div>':'')+'<div>'+esc(body)+'</div>'+
  '<div class="workCitation">'+(note?'<span>'+esc(note)+'</span>':'')+links+'</div>'+checkProof(v||u)+'</div>';
}
function workSourceRow(gid,pid){
 const passages=componentSourceRows.get(gid)?.get(pid)||[];
 return '<article class="workSourceRow" data-source-work="'+esc(pid)+'"><div class="workLabel">'+relatedPaperButton(pid)+
  '</div><div class="workExamples">'+passages.map(note=>workPassage(originalWorks[pid],note)).join('')+'</div></article>';
}
function groupInfo(g){
 const sorted=[...(visibleMethodWorks().get(g.id)||[])].sort(orderPapers);
 const list=sorted.length?'<section class="workSources"><h3>Arbeiten und Fundstellen <span class="sourceCount">('+sorted.length+')</span></h3>'+sorted.map(pid=>workSourceRow(g.id,pid)).join('')+'</section>':
  '<p class="workSourcesEmpty">In dieser Ansicht ist keine Arbeit direkt mit dem Baustein verbunden.</p>';
 return '<section class="infobox"><h2>'+esc(g.name)+'</h2>'+hierarchyText(g.id)+componentParents(g.id)+groupGuideLinks(g.id)+list+'</section>';
}
function topicInfo(topic){
 const works=visibleMethodWorks(),unique=new Set(),records=[];
 const structure=scene.edges.filter(e=>e.t==='task');
 const visibleLinks=new Set(structure.map(e=>e.a+'/'+e.b));
 const trails=typeof methodPaths==='undefined'?[]:(methodPaths[topic.id]||[]);
 const visibleComponents=new Set();
 for(const trail of trails){
  let from=topic.id;
  if(trail.every(to=>{const linked=visibleLinks.has(from+'/'+to);from=to;return linked})){
   visibleComponents.add(trail[trail.length-1]);
  }
 }
 if(typeof methodPaths==='undefined'){
  for(const e of structure)if(e.a===topic.id&&groups.has(e.b))visibleComponents.add(e.b);
 }
 for(const gid of visibleComponents){
  const docs=[...(works.get(gid)||[])].sort(orderPapers);
  docs.forEach(pid=>unique.add(pid));
  records.push({gid,docs});
 }
 const contents=renderBranchRows(topic.id,records,row=>
  '<tr class="guideSourceRow" data-guide-component="'+esc(row.gid)+'"><th scope="row">'+btn(groups.get(row.gid).name,'approach',row.gid,'byAuthor')+
  '</th><td>'+(row.docs.length?row.docs.map(relatedPaperButton).join(' '):'–')+'</td></tr>',2);
 const n=records.length,summary=n+' '+(n===1?'Baustein':'Bausteine')+' · '+unique.size+' '+(unique.size===1?'Arbeit':'Arbeiten');
 const table=n?'<div class="topicMatches"><table><thead><tr><th scope="col">Baustein</th><th scope="col">Arbeiten</th></tr></thead><tbody>'+contents+'</tbody></table></div>':
  (structure.some(e=>e.a===topic.id)&&typeof guideGroupsSummary==='function'?guideGroupsSummary(topic.id):
   '<p class="workSourcesEmpty">In dieser Ansicht ist keine Untergliederung der Leitfrage sichtbar.</p>');
 return '<section class="infobox" data-guide="'+esc(topic.id)+'"><div class="topicCategory">Methodische Leitfrage</div><h2>'+esc(topic.name)+'</h2>'+hierarchyText(topic.id)+(n?'<p>'+summary+'</p>':'')+table+'</section>';
}

function familyMark(type){
 const k=kind[type],line=k.d?' stroke-dasharray="'+k.d+'"':'';
 return '<span class="relationName"'+(k.description?' title="'+esc(k.description)+'"':'')+' style="color:'+k.c+'"><svg width="29" height="12" viewBox="0 0 29 12" aria-hidden="true"><path d="M1 6H'+(directional(type)?21:28)+'" stroke="currentColor" stroke-width="2.3"'+line+'/>'+(directional(type)?'<path d="M19 1L28 6 19 11Z" fill="currentColor"/>':'')+'</svg>'+esc(k.v)+'</span>';
}
function componentProof(e){
 const newer=ideas[e.toIdea],older=ideas[e.fromIdea];
 return '<div class="transferExample"><div><strong>Umsetzung in '+esc(papers[e.a].cite)+'</strong> '+esc(e.toLabel||newer?.name)+'</div><div><strong>Vorlage aus '+esc(papers[e.b].cite)+'</strong> '+esc(e.fromLabel||older?.name)+'</div></div>';
}
function evidenceFor(e){
 
 if(e.resourceId)return resourceEvidence(e);
 if(e.t==='task')return methodGroupProof(e);
 if(e.t==='belongs'&&e.sources)return componentUseRow(e);
 if(e.t==='belongs')return e.variants.map(id=>{const i=ideas[id];return '<div>'+esc(i.name)+' <span class="muted">'+esc(i.paperSpot)+'</span> '+originalNote(i)+checkProof(i)+'</div>'}).join('');
 const pair=e.pair||literaturePairs.get(pairKey(e.a,e.b));
 const records=pair?paperPairEvidence(pair):[e];
 const remaining=records.filter(x=>x.id!==e.id);
 function renderSource(x){
  const heading='<strong class="evidenceRole">'+esc(evidenceExplanation(x))+'</strong>';
  return heading+(x.d?'<p>'+esc(x.d)+'</p>':'')+checkProof(x)+(x.evidenceRole==='inherit'&&(x.fromLabel||x.toLabel)?componentProof(x):'')+dualSources(x);
 }
 const details=remaining.length?'<details class="otherRoleProof"><summary>Weitere Belege für dieses Paar ('+remaining.length+')</summary>'+
  remaining.map(x=>'<div class="otherRole">'+renderSource(x)+'</div>').join('')+'</details>':'';
 return '<div class="proofItem">'+renderSource(e)+details+'</div>';
}
function evidenceHeading(e){
 return nodeButton(e.a)+' <span class="predicate">'+esc(edgePhrase(e))+' <span aria-label="Richtung">→</span></span> '+nodeButton(e.b);
}
function relationPaper(e,focal){
 const other=focal===e.a?e.b:e.a;
 return [other,e.citing,e.a,e.b].find(id=>papers[id]);
}
function yearFor(e,focal){return papers[relationPaper(e,focal)]?.year||0}
function sortedEdges(edges,focus){
 return edges.slice().sort((a,b)=>orderPapers(relationPaper(a,focus),relationPaper(b,focus))||longName(a.a).localeCompare(longName(b.a),'de')||longName(a.b).localeCompare(longName(b.b),'de'));
}
function proofRow(e,focus){
 const yr=yearFor(e,focus),tag=yr?'<span class="eYear">'+yr+'</span>':'';
 return '<div class="ev edge" data-year="'+yr+'" data-type="'+e.t+'" style="--rel:'+kind[e.t].c+'">'+tag+'<div class="evInner"><div class="relationEnds">'+evidenceHeading(e)+'</div><div>'+evidenceFor(e)+'</div></div></div>';
}
// A branch belongs to its selected node and direction. Toggling one paper's
// citations must not affect the next paper or its incoming citations.
const proofBranches=new Map();
function branchAttributes(key,initiallyOpen){
 const open=proofBranches.has(key)?proofBranches.get(key):initiallyOpen;
 return ' data-branch="'+esc(key)+'" data-initial="'+(open?'open':'closed')+'"'+(open?' open':'');
}
function rememberBranches(container){
 for(const item of container.querySelectorAll('details[data-branch]')){
  if((item.dataset.initial==='open')!==item.open)proofBranches.set(item.dataset.branch,item.open);
 }
}
function byType(edges,focus,side){
 const types=relationOrder.filter(t=>edges.some(e=>e.t===t));
 return types.map((t,index)=>{
  const subset=sortedEdges(edges.filter(e=>e.t===t),focus);
  const key=[S.topic,focus||'all',side,t].filter(Boolean).join('/');
  const header=familyMark(t)+' <span class="branchCount">'+subset.length+'</span>';
  const body=subset.map(e=>proofRow(e,focus)).join('');
  return '<details class="typeGroup" data-type="'+t+'"'+branchAttributes(key,Boolean(focus)&&index===0)+'><summary><span class="typeCaption">'+header+'</span></summary><div class="typeRows">'+body+'</div></details>';
 }).join('');
}
function directionSection(edges,id,side,title,initiallyOpen){
 if(!edges.length)return '';
 return '<details class="dirGroup" data-direction="'+side+'"'+branchAttributes([S.topic,id,side].filter(Boolean).join('/'),initiallyOpen)+'><summary><span class="dirCaption">'+esc(title)+'</span><span class="branchCount">'+edges.length+'</span></summary><div class="dirTypes">'+byType(edges,id,side)+'</div></details>';
}
function directDegreeIndex(edges){
 const index=new Map(),seen=new Set();
 function add(id,other){
  if(!index.has(id))index.set(id,{neighbors:new Set(),edges:0,in:0,out:0,undirected:0});
  const row=index.get(id);
  if(other!==id)row.neighbors.add(other);
  return row;
 }
 for(const e of edges){
  if(seen.has(e.id))continue;
  seen.add(e.id);
  const a=add(e.a,e.b),b=add(e.b,e.a);
  a.edges++;
  if(a!==b)b.edges++;
  if(directional(e.t)){a.out++;b.in++}
  else{a.undirected++;if(a!==b)b.undirected++}
 }
 return index;
}

// A pair of papers is drawn as a single connection. An inherited component
// supplies the primary label when the same papers also have a citation record.
const registerLinks=[
 ...Array.from(literaturePairs.values(),pair=>pair.transfers[0]||pair.base).filter(Boolean),
 ...resourceEdges,...membership,...componentEdges,...methodGroupEdges
];
const registerDegree=directDegreeIndex(registerLinks);
const emptyDegree={neighbors:new Set(),edges:0,in:0,out:0,undirected:0};
let lastDegreeEdges=null,visibleDegree=new Map();
function nodeDegrees(id){
 if(scene.edges!==lastDegreeEdges){
  visibleDegree=directDegreeIndex(scene.edges);
  lastDegreeEdges=scene.edges;
 }
 return {visible:visibleDegree.get(id)||emptyDegree,total:registerDegree.get(id)||emptyDegree};
}
function degreeText(pair){
 const v=pair.visible,t=pair.total,vn=v.neighbors.size,tn=t.neighbors.size;
 if(v.edges===t.edges && vn===tn){
  return vn+(vn===1?' direkter Nachbar':' direkte Nachbarn')+' · '+v.edges+(v.edges===1?' Verbindung':' Verbindungen');
 }
 return vn+' von '+tn+(tn===1?' direktem Nachbarn':' direkten Nachbarn')+' · '+v.edges+' von '+t.edges+(t.edges===1?' Verbindung':' Verbindungen')+' sichtbar';
}
function nodeDegreeMarkup(id,detailed=false,pair=nodeDegrees(id)){
 const v=pair.visible,t=pair.total;
 const attributes='data-node-degree="'+esc(id)+'" data-visible-neighbors="'+v.neighbors.size+'" data-total-neighbors="'+t.neighbors.size+'" data-visible-edges="'+v.edges+'" data-total-edges="'+t.edges+'" data-visible-in="'+v.in+'" data-total-in="'+t.in+'" data-visible-out="'+v.out+'" data-total-out="'+t.out+'" data-visible-undirected="'+v.undirected+'" data-total-undirected="'+t.undirected+'"';
 const hint='Gezählt werden unmittelbar verbundene Knoten und die zugehörigen Linien. Ein Knoten mit mehreren Linien zählt als ein Nachbar.';
 const text=degreeText(pair);
 if(!detailed)return '<small class="nodeDegreeBrief" '+attributes+' title="'+hint+'">'+text+'</small>';
 const direction=(label,key)=>label+' '+(v[key]===t[key]?v[key]:v[key]+' von '+t[key]);
 return '<div class="nodeDegreeDetail" '+attributes+' title="'+hint+'"><b>'+text+'</b> <span>'+
  [direction('Ausgehend','out'),direction('Eingehend','in')].join(' · ')+'</span></div>';
}
let detailRadius=1,detailProfile=null;
function appendNeighbourhood(container,id){
 if(!detailProfile||detailProfile.anchor!==id)detailProfile=radiusProfile(id,registerLinks);
 const profile=detailProfile;
 const depth=Math.min(detailRadius,profile.maximum);
 const list=profile.paths;
 const levels=Array.from({length:depth},()=>[]);
 for(const [other,entry] of list){
  if(entry.d>0&&entry.d<=depth)levels[entry.d-1].push(other);
 }
 const count=levels.reduce((n,ids)=>n+ids.length,0);
 const kindIndex=id=>topics.has(id)?0:typeof methodGroups!=='undefined'&&methodGroups.has(id)?1:
  groups.has(id)?2:resourceById[id]?4:3;
 const labels=['Leitfragen','Methodengruppen','Bausteine','Arbeiten','Ressourcen'];
 const ordered=(a,b)=>{
  if(originalWorks[a]&&originalWorks[b])return orderPapers(a,b);
  return longName(a).localeCompare(longName(b),'de');
 };
 const grouped=levels.map((ids,i)=>{
  const distance=i+1,groupsAtDepth=labels.map(()=>[]);
  for(const other of ids)groupsAtDepth[kindIndex(other)].push(other);
  const entries=groupsAtDepth.map((batch,k)=>{
   if(!batch.length)return '';
   return '<div class="hopType"><div class="hopTypeName">'+labels[k]+'</div><ul>'+
    batch.sort(ordered).map(other=>'<li data-neighbor-id="'+esc(other)+'">'+nodeButton(other)+'</li>').join('')+'</ul></div>';
  }).join('');
  return '<details class="hopGroup" data-distance="'+distance+'"'+branchAttributes('radius/'+id+'/'+distance,false)+'>'+
   '<summary>'+distance+(distance===1?' Schritt':' Schritte')+' <span class="branchCount">'+ids.length+'</span></summary>'+
   entries+'</details>';
 }).join('');
 const empty='<p class="localEmpty">Im Wissensgraphen ist kein direkter Nachbar belegt.</p>';
 const min=profile.maximum?1:0;
 const stepper='<span class="detailStepper" role="group" aria-label="Reichweite im Gesamtnetz">'+
  '<button type="button" id="detailDepthLess" aria-label="Einen Verbindungsschritt weniger"'+(depth<=min?' disabled':'')+'>−</button>'+
  '<input type="number" step="1" id="detailDepth" aria-label="Anzahl Verbindungsschritte im Gesamtnetz" min="'+min+'" max="'+profile.maximum+'" value="'+depth+'"'+(profile.maximum<=1?' disabled':'')+'>'+
  '<button type="button" id="detailDepthMore" aria-label="Einen Verbindungsschritt mehr"'+(depth>=profile.maximum?' disabled':'')+'>+</button></span>';
 const card='<section id="localNeighbours" data-anchor="'+esc(id)+'" data-depth="'+depth+'" data-count="'+count+
  '" aria-label="Nachbarschaft nach Verbindungsschritten"><h3 class="reachHead">'+stepper+'Nachbarn</h3>'+(count?grouped:empty)+'</section>';
 const previous=container.querySelector('#localNeighbours');
 if(previous)previous.outerHTML=card;
 else container.querySelector('.focusedEvidence').insertAdjacentHTML('beforeend',card);
}
function changeDetailReach(value,focusId){
 const box=$('#localNeighbours'),field=$('#detailDepth');
 if(!box||!field)return;
 if(!Number.isInteger(value)){field.value=box.dataset.depth;return}
 const next=Math.max(Number(field.min),Math.min(Number(field.max),value));
 field.value=String(next);
 if(next===Number(box.dataset.depth))return;
 detailRadius=next;
 rememberBranches($('#info'));appendNeighbourhood($('#info'),box.dataset.anchor);
 if(focusId){
  const preferred=document.getElementById(focusId);
  const target=preferred&&!preferred.disabled?preferred:$('#detailDepth');
  target.focus({preventScroll:true});
 }
}
$('#info').addEventListener('click',e=>{
 const step=e.target.closest('#detailDepthMore,#detailDepthLess');
 if(step)changeDetailReach(Number($('#localNeighbours').dataset.depth)+(step.id==='detailDepthMore'?1:-1),step.id);
});
$('#info').addEventListener('change',e=>{
 if(e.target.id==='detailDepth')changeDetailReach(e.target.valueAsNumber,null);
});
$('#info').addEventListener('keydown',e=>{
 if(e.target.id==='detailDepth'&&e.key==='Enter'){
  e.preventDefault();changeDetailReach(e.target.valueAsNumber,'detailDepth');
 }
});
function appendNodeDegree(container,id,pair=nodeDegrees(id)){
 container.querySelector('.focusedEvidence h2').insertAdjacentHTML('afterend',nodeDegreeMarkup(id,true,pair));
 appendNeighbourhood(container,id);
}

function updateDetail(){
 syncClusterContext();
 syncLocalControls();
 const architecture=$('#panel').classList.contains('archActive');
 const id=architecture?(openPublication||archCarryNode):S.sel,g=groups.get(id);
 syncSelectionBadge(architecture);
 const edge=architecture?archEvidence.get(openArchEdge):S.edge&&scene.edges.find(e=>e.id===S.edge);
 const el=$('#info');rememberBranches(el);syncGuideMenus();
 const context=architecture&&architectureBlock?{key:architectureBlock,choice:activeVariant}:!architecture?networkCarry:null;
 if(context&&!id&&!edge){el.hidden=false;el.innerHTML=blockCard(context.key,context.choice,architecture);return}
 el.hidden=architecture&&!id&&!edge;
 if(el.hidden){el.textContent='';return}
 if(edge){
  el.innerHTML='<section class="infobox"><div>'+familyMark(edge.t)+'</div><h2>'+evidenceHeading(edge)+'</h2>'+evidenceFor(edge)+'</section>';
  return;
 }
 if(id){
  let card;
  if(topics.has(id))card=topicInfo(topics.get(id));
  else if(methodGroups.has(id))card=methodGroupInfo(methodGroups.get(id));
  else if(g)card=groupInfo(g);
  else card=paperInfo(papers[id]);

  const outgoing=[],incoming=[];
  const detailLinks=registerLinks;
  for(const link of detailLinks){
   if(link.a===id)outgoing.push(link);
   if(link.b===id)incoming.push(link);
  }
  const evidence='<section class="evidence focusedEvidence"><h2>Verbindungen und Nachbarschaft</h2>'+
   directionSection(outgoing,id,'out','Ausgehend · Pfeil beginnt hier',false)+
   directionSection(incoming,id,'in','Eingehend · Pfeil endet hier',false)+'</section>';
  el.innerHTML=card+evidence;
  if(architecture&&openPublication&&shownCore.has(id)){
   const reasons=shownCore.get(id);
   el.querySelector('.paperSummary')?.insertAdjacentHTML('afterend','<p class="basisUse"><strong>Umsetzungsvorlage · '+esc(scopedBlock(architectureBlock,activeVariant).name)+'</strong><br>'+esc(reasons.join(' '))+'</p>');
  }
  if(architecture?id===retainedArchPaper:id===facetOutsideId)el.querySelector('.infobox h2').insertAdjacentHTML('afterend','<p class="facetNote" data-filter-exception="true">Die Auswahl liegt ausserhalb der aktiven Filter und zählt nicht als Treffer.</p>');
  if(architecture&&openPublication){
   const shown=Array.from(archEvidence.values());
   const pair={visible:directDegreeIndex(shown).get(id)||emptyDegree,total:registerDegree.get(id)||emptyDegree};
   appendNodeDegree(el,id,pair);
  }else appendNodeDegree(el,id);
  return;
 }
 el.innerHTML='<details class="evidence globalEvidence"'+branchAttributes('all',false)+'><summary>Verbindungen im sichtbaren Netz <span class="branchCount">'+scene.edges.length+'</span></summary><div class="groupsBody"></div></details>';
 fillOnOpen(el.firstElementChild,()=>byType(scene.edges,null,'all'));
 const rows=usedWorks();if(!rows.length)return;
 el.insertAdjacentHTML('beforeend','<details class="evidence globalEvidence usedWorks"'+branchAttributes('used',false)+'><summary>Meistgenutzte Arbeiten <span class="branchCount">'+rows.length+'</span></summary><div class="groupsBody"></div></details>');
 const used=el.lastElementChild;
 fillOnOpen(used,()=>usedTable(rows));
 used.addEventListener('click',e=>{
  const key=e.target.closest('[data-used-sort]')?.dataset.usedSort,all=e.target.closest('[data-used-all]');
  if(all)usedAll=!usedAll;else if(key)usedSort={key,flip:usedSort.key===key&&!usedSort.flip};else return;
  const left=used.querySelector('.topicMatches').scrollLeft;
  used.querySelector('.groupsBody').innerHTML=usedTable(rows);
  used.querySelector('.topicMatches').scrollLeft=left;
  // Only after the rows went away the control may lie outside the view; more rows appear where the reader looks.
  used.querySelector(all?'[data-used-all]':'[data-used-sort="'+key+'"]').focus({preventScroll:!all||usedAll});
 });
}
function fillOnOpen(details,render){
 const body=details.querySelector('.groupsBody'),fill=()=>{if(details.open&&!body.children.length)body.innerHTML=render()};
 details.addEventListener('toggle',fill);fill();
}
// The works that other works of the visible network use. An edge of the network is a pair of works in its strongest shown role
// and counts once, at the work it leads to. The pairs whose works share an author stand apart in `own`: using one's own
// earlier work says little about its weight, so they do not rank.
// Each author as surname and first given name, without accents and case. Two are the same with the same surname and given name;
// a given name that is only an initial stands for every one it begins.
const authorNames=new Map(D.papers.map(p=>[p.id,p.authors.map(name=>norm(name).trim().split(/\s+/)).filter(words=>words[0]).map(words=>
 ({surname:words.at(-1).replace(/[^\p{L}\p{N}]/gu,''),given:words[0].split(/[^\p{L}\p{N}]+/u).find(Boolean)||''}))]));
const sameAuthor=(x,y)=>x.surname===y.surname&&(x.given===y.given||Math.min(x.given.length,y.given.length)===1&&x.given[0]===y.given[0]);
const shareAuthor=(a,b)=>authorNames.get(a).some(x=>authorNames.get(b).some(y=>sameAuthor(x,y)));
function usedWorks(){
 const rows=new Map();
 for(const {a,b,t} of scene.edges){
  if(!papersLegend.includes(t))continue;
  if(!rows.has(b)){
   const p=originalWorks[b],tier=tierDefinitions.findIndex(d=>d.code===D.paperTiers[b]);
   rows.set(b,{id:b,title:shortTitle(b),cite:p.cite,year:Number(p.year)||0,tier:tier<0?tierDefinitions.length:tier,theme:clusterAtlas.sub[b]||clusterInfo(b).label,extends:0,compares:0,cites:0,own:{extends:0,compares:0,cites:0}});
  }
  const row=rows.get(b);
  (shareAuthor(a,b)?row.own:row)[t]++;
 }
 return [...rows.values()];
}
// `up`: the first click on the header sorts upwards; the others start with the largest number.
// The counts stand beside the title, where a phone shows them.
const usedColumns=[{key:'title',label:'Arbeit',up:true},{key:'extends',label:'bauen darauf auf'},{key:'compares',label:'vergleichen sich'},{key:'cites',label:'zitieren'},
 {key:'year',label:'Jahr'},...(tierDefinitions.length?[{key:'tier',label:'Literaturstufe',up:true}]:[]),{key:'theme',label:'Thema',up:true}];
const USED_ROWS=20; // shown at first; most of the others are only cited
let usedSort={key:'extends',flip:false},usedAll=false;
function usedTable(rows){
 const column=usedColumns.find(c=>c.key===usedSort.key),upward=Boolean(column.up)!==usedSort.flip;
 const order=(a,b)=>{
  const x=a[column.key],y=b[column.key],d=typeof x==='string'?x.localeCompare(y,'de'):x-y;
  return (upward?d:-d)||b.extends-a.extends||b.compares-a.compares||b.cites-a.cites||a.cite.localeCompare(b.cite,'de');
 };
 const head=usedColumns.map(c=>'<th scope="col"'+(c===column?' aria-sort="'+(upward?'ascending':'descending')+'"':'')+'><button type="button" class="byAuthor" data-used-sort="'+c.key+'">'+esc(c.label)+'</button></th>').join('');
 const cell=(r,key)=>key==='title'?'<th scope="row">'+relatedPaperButton(r.id)+'</th>':'<td>'+esc(key==='year'?r.year||'':key==='tier'?tierStatus[tierKeyOf(r.id)].text:r[key])+(r.own[key]?' <span class="muted ownUse">+ '+r.own[key]+' eigene</span>':'')+'</td>';
 return '<p class="muted">So viele Arbeiten im sichtbaren Netz nutzen eine Arbeit, jede einmal in ihrer stärksten Rolle gezählt; neue sind womöglich noch nicht genutzt. «Eigene» haben eine Autorin oder einen Autor mit ihr gemeinsam und zählen für die Reihenfolge nicht.</p><div class="topicMatches"><table><thead><tr>'+head+'</tr></thead><tbody>'+
  rows.sort(order).slice(0,usedAll?rows.length:USED_ROWS).map(r=>'<tr data-used-work="'+esc(r.id)+'">'+usedColumns.map(c=>cell(r,c.key)).join('')+'</tr>').join('')+'</tbody></table></div>'+
  (rows.length>USED_ROWS?'<button type="button" class="byAuthor" data-used-all aria-expanded="'+usedAll+'">'+(usedAll?'Weniger zeigen':'Alle zeigen')+' <span class="branchCount">'+(usedAll?USED_ROWS:rows.length)+'</span></button>':'');
}

const svg=$('#network'),visual=$('#visual');
const papersLegend=['extends','compares','cites'];
const statusInfo={...resourceTypes,...periodStatus,...tierStatus};
function artwork(k){
 const c=kind[k].c,d=kind[k].d||'',arrow=directional(k);
 return '<svg class="sample" width="26" height="10" viewBox="0 0 26 10" aria-hidden="true"><path d="M1 5H'+(arrow?19:25)+'" fill="none" stroke="'+c+'" stroke-dasharray="'+d+'" stroke-width="1.7"/>'+(arrow?'<path d="M17 1L25 5L17 9Z" fill="'+c+'"/>':'')+'</svg>';
}
function initLegends(){
 $('#defs').innerHTML=Object.entries(kind).filter(([k])=>directional(k)).map(([k,s])=>'<marker id="tip-'+k+'" viewBox="0 0 9 8" refX="8.5" refY="4" markerWidth="11.5" markerHeight="11.5" orient="auto" markerUnits="userSpaceOnUse"><path d="M0 .25L8.65 4 0 7.75 1.6 4Z" fill="'+s.c+'"/></marker>').join('');
 paintFacetControls();legendOnly();
}
const cap=(v,a,b)=>Math.min(b,Math.max(a,v));
// Region outlines from the geometry: convex counter-clockwise polygons of [x, y] points around their nodes (layout_outline).
const outlinePath=points=>'M'+points.map(p=>p[0]+','+p[1]).join('L')+'Z';
function outlineBox(points){ // bounding box, its centre and half sides
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const [x,y] of points){x0=Math.min(x0,x);y0=Math.min(y0,y);x1=Math.max(x1,x);y1=Math.max(y1,y)}
 return {x0,y0,x1,y1,x:(x0+x1)/2,y:(y0+y1)/2,rx:(x1-x0)/2,ry:(y1-y0)/2};
}
const outlineSupport=(points,nx,ny)=>points.reduce((best,p)=>p[0]*nx+p[1]*ny>best[0]*nx+best[1]*ny?p:best); // farthest along (nx, ny)
function outlineDistance(points,x,y){ // 0 inside or on the outline, else the distance to its nearest edge
 let inside=true,d=Infinity;
 for(let i=0;i<points.length;i++){
  const [ax,ay]=points[i],[bx,by]=points[(i+1)%points.length],ex=bx-ax,ey=by-ay,t=cap(((x-ax)*ex+(y-ay)*ey)/(ex*ex+ey*ey||1),0,1);
  if(ex*(y-ay)-ey*(x-ax)<0)inside=false;
  d=Math.min(d,Math.hypot(x-ax-t*ex,y-ay-t*ey));
 }
 return inside?0:d;
}
// The frame a region's caption and the fit read: the outline's bounding box, or a compact view's own ellipse frame.
const regionFrame=c=>c.outline&&!c.sector&&!c.wedge?outlineBox(c.outline):{x:c.x,y:c.y,rx:c.rx,ry:c.ry,x0:c.x-c.rx,y0:c.y-c.ry,x1:c.x+c.rx,y1:c.y+c.ry};
const clusterBar=document.getElementById('clusterBar');
const groupCircles=Object.values(clusterAtlas.groups);
let clusterDrawKey='';
const groupSwatch=c=>'<span class="clusterDot" style="--swatch:'+c.color+'" aria-hidden="true"></span>';
// The placement rule of the projection: a work keeps its recorded cluster, every other node follows its linked works.
const clusterEvidence=id=>clusterOf(id)===U.unassignedKey?'Der Knoten hat keine erfasste Zuordnung.':
 originalWorks[id]?'Im Eintrag erfasster Themencluster':'Schwerpunkt der verknüpften Arbeiten';
function syncClusterContext(){
 const box=$('#clusterContext'),id=S.sel;
 if(!id||!clusterAtlas.of[id]){box.hidden=true;return}
 const c=clusterInfo(id),tags=clusterAtlas.also[id]||[];
 box.hidden=false;
 const secondary=tags.length?' · Weitere Themen: '+tags.map(k=>clusterAtlas.groups[k]?.short||'').filter(Boolean).map(esc).join(', '):'';
 const sub=clusterAtlas.sub[id]?' › '+esc(clusterAtlas.sub[id]):'';
 box.innerHTML=groupSwatch(c)+'<strong>'+esc(c.label)+'</strong>'+sub+' · '+esc(clusterEvidence(id))+secondary;
}
function activeRegions(){
 if(mapLayoutMode==='radial'&&!(S.localMode&&S.localCompact))return [];
 if(S.localMode&&S.localCompact){
  const meta=localPositions&&neighborEllipseMaps.get(localPositions);
  return meta?[...meta.regions.values()]:[];
 }
 const visible=new Set(scene.ids.map(clusterOf));
 return groupCircles.filter(c=>visible.has(c.key));
}
const themeTextCanvas=document.createElement('canvas').getContext('2d');
// A cluster name's font size in map units in every view: 11.7 px on screen at overview scales,
// growing with the map from a scale of 0.78 on.
function clusterNameSize(scale){return Math.max(15,11.7/scale)}
function themeLines(label,available,size){
 themeTextCanvas.font='650 '+size+'px "Segoe UI",Arial,sans-serif';
 const lines=[];
 for(const word of label.split(' ')){
  if(!lines.length||themeTextCanvas.measureText(lines[lines.length-1]+' '+word).width>available)lines.push(word);
  else lines[lines.length-1]+=' '+word;
 }
 return lines;
}

function settleCompactCaptions(holder){
 const nodeRoot=$('#nodes');
 if(!nodeRoot.firstElementChild)return;
 holder.compactCaptionNodes=nodeRoot.firstElementChild;
 const inset=4,gap=3,frame=svg.getBoundingClientRect();
 const titles=Array.from(holder.querySelectorAll('g[data-region]>text'));
 for(const title of titles)title.removeAttribute('transform');
 const obstacles=Array.from(nodeRoot.querySelectorAll('.nshape,.nlabel,.labelhit,.selectionRing'),e=>e.getBoundingClientRect());
 const badge=$('#readout').getBoundingClientRect();
 if(badge.width&&badge.height)obstacles.push(badge);
 const clamp=(x,min,max)=>Math.max(min,Math.min(x,max));
 for(const title of titles){
  const box=title.getBoundingClientRect(),w=box.width,h=box.height;
  if(!w||!h)continue;
  const left=frame.left+inset,right=frame.right-inset-w,top=frame.top+inset,bottom=frame.bottom-inset-h;
  if(left>right||top>bottom)continue;
  const shape=title.parentElement.querySelector('path,ellipse').getBoundingClientRect();
  if(shape.right<frame.left||shape.left>frame.right||shape.bottom<frame.top||shape.top>frame.bottom)continue;
  const ox=clamp(box.left,left,right),oy=clamp(box.top,top,bottom);
  const known=obstacles.filter(b=>b.width&&b.height&&b.right+gap>=frame.left&&b.left-gap<=frame.right&&b.bottom+gap>=frame.top&&b.top-gap<=frame.bottom);
  const overlaps=(x,y,b)=>x+w>b.left-gap&&x<b.right+gap&&y+h>b.top-gap&&y<b.bottom+gap;
  let best=null,dist=Infinity;
  if(!known.some(b=>overlaps(ox,oy,b))){best=[ox,oy];}
  else{
   // The nearest free rectangle aligns with the starting point, a viewport edge,
   // or an obstacle edge. Scan those y levels and merge their blocked x ranges.
   const ys=new Set([oy,top,bottom]);
   for(const b of known){ys.add(clamp(b.top-gap-h,top,bottom));ys.add(clamp(b.bottom+gap,top,bottom))}
   for(const y of ys){
    if((y-oy)**2>=dist)continue;
    const intervals=known.filter(b=>y+h>b.top-gap&&y<b.bottom+gap)
                         .map(b=>[b.left-gap-w,b.right+gap]).sort((a,b)=>a[0]-b[0]);
    let cursor=left;
    const consider=end=>{
     if(end<cursor)return;
     const x=clamp(ox,cursor,end),d=(x-ox)**2+(y-oy)**2;
     if(d<dist){dist=d;best=[x,y]}
    };
    for(const [a,b] of intervals){
     if(b<=cursor)continue;
     if(a>=right)break;
     if(a>=cursor)consider(a);
     cursor=Math.max(cursor,b);if(cursor>right)break;
    }
    consider(right);
   }
  }
  const x=best?best[0]:ox,y=best?best[1]:oy,m=title.getScreenCTM();
  if(m&&m.a&&m.d)title.setAttribute('transform','translate('+((x-box.left)/m.a)+' '+((y-box.top)/m.d)+')');
  obstacles.push({left:x,top:y,right:x+w,bottom:y+h,width:w,height:h});
 }
}
function drawClusterRegions(){
 if(mapLayoutMode==='radial'&&!(S.localMode&&S.localCompact)){radialBackground();return}
 $('#clusterBands').removeAttribute('data-radial');
 const holder=$('#clusterBands'),regions=activeRegions(),compact=S.localMode&&S.localCompact;
 const scale=physicalScale(),size=clusterNameSize(scale),dy=size*1.12;
 const view=svg.viewBox.baseVal;
 const badgeRect=compact?$('#readout').getBoundingClientRect():null;
 const frame=compact?svg.getBoundingClientRect():null;
 const badge=badgeRect?.width&&frame?.width?{
  x:view.x+(badgeRect.left-frame.left)/scale,
  y:view.y+(badgeRect.top-frame.top)/scale,
  w:badgeRect.width/scale,h:badgeRect.height/scale
 }:null;
 const badgeKey=badge?[badge.x,badge.y,badge.w,badge.h].map(n=>Math.round(n*scale)).join('/'):'';
 const key=[+compact,badgeKey,lastGeometry,Math.round(size*5),...[view.x,view.y,view.width,view.height].map(x=>Math.round(x*scale)),...regions.map(c=>[c.key,c.x,c.y,c.sector?c.rx+'/'+c.ry:(c.outline||[]).join(';'),c.sid||''].join('/'))].join('|');
 if(key===clusterDrawKey){
  if(compact&&holder.compactCaptionNodes!==$('#nodes').firstElementChild)settleCompactCaptions(holder);
  return;
 }
 clusterDrawKey=key;
 const placed=[];
 const obstacles=scene.nodes.flatMap(n=>{
  const label=scene.labelMap?.get(n.id)?.box,r=nodeR(n.id);
  return [{x:n.x-r,y:n.y-r,w:2*r,h:2*r},...(label?[label]:[])];
 });
 holder.innerHTML=regions.map(c=>{
  const text=c.label,f=regionFrame(c);
  const width=Math.max(96/scale,Math.min(2*f.rx*.86,295/scale)),lines=themeLines(text,width,size);
  const w=Math.max(...lines.map(line=>themeTextCanvas.measureText(line).width)),h=dy*lines.length;
  const y0=f.y-f.ry+Math.max(compact?7:17,3/scale),gap=4/scale;
  let box,score=Infinity;
  // Keep the full caption in frame when its cluster centre is visible. This
  // matters on phones, where names can extend beyond a small region.
  const inFrame=view.width>0&&f.x>=view.x&&f.x<=view.x+view.width&&f.y>=view.y&&f.y<=view.y+view.height;
  const shifts=[[0,0],[0,h+gap],[0,-h-gap],[-w*.45,0],[w*.45,0],[0,2*(h+gap)],[0,-2*(h+gap)],
                [-w*.55,h+gap],[w*.55,h+gap],[-w*.55,-h-gap],[w*.55,-h-gap]];
  if(badge){
   shifts.push([0,badge.y-y0-h-3*gap],[badge.x+badge.w+3*gap-f.x+w/2,0]);
  }
  const below=f.ry*2+gap;
  shifts.push([0,below],[-f.rx-w/2-gap,f.ry-h/2],[f.rx+w/2+gap,f.ry-h/2]);
  for(const sign of [-1,1])for(const fraction of [.5,.8,1.1]){
   shifts.push([sign*f.rx*fraction,-h-gap],[sign*f.rx*fraction,below],
               [sign*(f.rx+w/2+gap),f.ry-h/2+f.ry*(fraction-.8)]);
  }
  if(inFrame&&scale<.035){
   // On a phone a two-line caption can be wider than its entire cluster.
   // Offer spare viewport cells as fallbacks after all nearby positions.
   for(let i=0;i<=9;i++)for(let j=0;j<=9;j++){
    const tx=view.x+gap+(view.width-2*gap-w)*i/9,ty=view.y+gap+(view.height-2*gap-h)*j/9;
    shifts.push([tx-f.x+w/2,ty-y0]);
   }
  }
  for(const [dx,off] of shifts){
   let px=f.x-w/2+dx,py=y0+off;
   if(inFrame){
    px=cap(px,view.x+gap,view.x+view.width-gap-w);
    py=cap(py,view.y+gap,view.y+view.height-gap-h);
   }
   const next={x:px,y:py,w,h};
   const area=placed.reduce((sum,b)=>sum+intersection({x:px-gap,y:py-gap,w:w+2*gap,h:h+2*gap},b),0);
   const pad=Math.max(2/scale,size*.12),safe={x:px-pad,y:py-pad,w:w+2*pad,h:h+2*pad};
   const hidden=obstacles.reduce((acc,b)=>acc+intersection(safe,b),0);
   const covered=badge?intersection(safe,badge):0;
   const cost=(covered?1e12+covered:0)+area*2e6+hidden*1e4+(Math.abs(px-f.x+w/2)+Math.abs(py-y0))*.2+Math.abs(dx)+Math.abs(off);
   if(cost<score){score=cost;box=next}
   if(!covered&&!area&&!hidden&&!dx&&!off)break;
  }
  placed.push(box);
  const x=box.x+box.w/2;
  const words=lines.map((line,i)=>'<tspan x="'+x+'" y="'+(box.y+size+i*dy)+'">'+esc(line)+(i<lines.length-1?' ':'')+'</tspan>').join('');
  return '<g data-region="'+esc(c.key)+'" aria-label="'+esc(text)+'">'+(c.sector?'<path d="'+sectorPath(c)+'" stroke-linejoin="round"':'<path d="'+outlinePath(c.outline)+'"')+' fill="'+c.color+'" fill-opacity=".045" stroke="'+c.color+'" stroke-opacity=".62" stroke-width="1.15" vector-effect="non-scaling-stroke"/>'+
   '<text text-anchor="middle" font-size="'+size+'" font-weight="650" fill="'+c.color+'" stroke="var(--graph-cluster-halo)" stroke-width="'+size*.25+'" stroke-linejoin="round" paint-order="stroke">'+words+'</text></g>';
 }).join('');
 if(compact)settleCompactCaptions(holder);
}
function isolateCluster(key){
 if(key&&!clusterAtlas.groups[key])return;
 const next=key===clusterScope?'':key;
 if(S.localMode)exitLocalView();
 if(next&&S.sel&&clusterOf(S.sel)!==next){clearSelection();setHash(null,'')}
 clusterScope=next;S.edge=S.hover=S.hoverEdge=null;
 makeScene();
 if(next&&scene.nodes.length)frameLocalNodes(1);else if(!next)fitAll();
 paintNetwork();updateDetail();
}
let clusterTabWidth=-1,clusterTabFrame=0;
function fitClusterTabs(){ // as many tabs per row as fit with every name on at most two lines; a new row only before a third
 const width=clusterBar.clientWidth,tabs=[...clusterBar.querySelectorAll('.clusterJump:not(.allClusters)')];
 if(!width||width===clusterTabWidth||!tabs.length||matchMedia('(max-width:560px)').matches)return;
 clusterTabWidth=width;
 const height=clusterBar.offsetHeight;
 const lines=tab=>{ // a name wider than its tab (one long word) counts as too long
  const box=tab.getBoundingClientRect(),range=document.createRange();range.selectNodeContents(tab.lastElementChild);
  const rects=[...range.getClientRects()];
  return rects.some(r=>r.right>box.right+.5)?Infinity:new Set(rects.map(r=>Math.round(r.top))).size;
 };
 const set=(columns,rows)=>{clusterBar.style.setProperty('--cluster-columns',String(columns));clusterBar.style.setProperty('--cluster-rows',String(rows))};
 for(let n=tabs.length;n>=1;n--){
  const rows=Math.ceil(tabs.length/n);
  set(n,rows);
  if(n===1||tabs.every(tab=>lines(tab)<=2)){set(Math.ceil(tabs.length/rows),rows);break} // even rows, never narrower
 }
 if(clusterBar.offsetHeight!==height){sizeMapWindow();refreshMapFrame()} // the ribbon's height moves the map down or up
}
function syncClusterNav(){
 drawClusterRegions();
 if(!clusterBar.children.length){
  clusterBar.innerHTML='<span class="clusterTitle">Themencluster</span><button type="button" data-cluster="" class="clusterJump allClusters" title="Alle Themencluster einblenden">Alle</button>'+
   groupCircles.map(c=>'<button type="button" data-cluster="'+esc(c.key)+'" class="clusterJump" title="'+esc(c.label)+' · '+c.size+' Knoten dieses Clusters isolieren">'+groupSwatch(c)+'<span>'+esc(c.label)+'</span></button>').join('');
  new ResizeObserver(()=>{cancelAnimationFrame(clusterTabFrame);clusterTabFrame=requestAnimationFrame(fitClusterTabs)}).observe(clusterBar);
  clusterBar.addEventListener('click',event=>{
   const b=event.target.closest('button[data-cluster]');if(b)isolateCluster(b.dataset.cluster);
  });
 }
 for(const b of clusterBar.querySelectorAll('button')){
  b.setAttribute('aria-pressed',String(b.dataset.cluster===clusterScope));
 }
 return true;
}

function viewport(){const b=svg.getBoundingClientRect();return {w:b.width||1280,h:b.height||630}}
function fitBounds(){
 const ns=scene.nodes.length?scene.nodes:[{x:NetLayout.base.width/2,y:NetLayout.base.height/2}];
 const labels=labelPositions(scene.nodes),bounds=ns.map(n=>{
  const b=labels.get(n.id),r=n.id?nodeR(n.id):1;
  return b?{l:Math.min(n.x-r,b.box.x),r:Math.max(n.x+r,b.box.x+b.box.w),t:Math.min(n.y-r,b.box.y),b:Math.max(n.y+r,b.box.y+b.box.h)}:{l:n.x-r,r:n.x+r,t:n.y-r,b:n.y+r};
 });
 if((!S.localMode&&(clusterScope||scene.ids.length===clusterCoordinates.size))||(S.localMode&&S.localCompact)){
  for(const c of activeRegions()){const f=regionFrame(c);bounds.push({l:f.x0,r:f.x1,t:f.y0,b:f.y1})}
 }
 if(mapLayoutMode==='radial'&&!S.localMode&&!clusterScope&&scene.ids.length===clusterCoordinates.size){
  const a=radialAtlas();bounds.push({l:-1.22*a.radius*a.stretch,r:1.22*a.radius*a.stretch,t:-1.23*a.radius,b:1.23*a.radius});
 }
 const left=Math.min(...bounds.map(b=>b.l))-60,right=Math.max(...bounds.map(b=>b.r))+60,top=Math.min(...bounds.map(b=>b.t))-42,bottom=Math.max(...bounds.map(b=>b.b))+42;
 const v=viewport(),asp=v.w/v.h,W=Math.max(right-left,(bottom-top)*asp,160),H=W/asp;
 S.fit={x:(left+right)/2,y:(top+bottom)/2,w:W,h:H};
}
let lastReadingCenter=null;
function physicalScale(){return S.cameraScale||1}
function nativeZoom(){return S.fit?S.fit.w/viewport().w:1}
function cameraTo(z,x,y){
 const nz=nativeZoom();S.zoom=cap(z,.45,Math.max(18,4.5*nz));S.cameraScale=S.zoom/nz;S.cam={x,y};applyCamera();
}
function applyCamera(){
 if(!S.fit)return;
 const v=viewport(),k=physicalScale(),w=v.w/k,h=v.h/k;
 S.zoom=S.fit.w/w;
 S.fit.h=S.fit.w*v.h/v.w;
 svg.setAttribute('viewBox',[S.cam.x-w/2,S.cam.y-h/2,w,h].join(' '));const scale=physicalScale();if(scale>=.79)lastReadingCenter={x:S.cam.x,y:S.cam.y};syncMapScroll();syncClusterNav()}
// A fit first sizes the map window to the page as it stands (the first camera fills the cluster strip above the map):
// a later resize keeps the centre and scale and would cut the edges of a frame fitted to the older window.
function fitAll(){sizeMapWindow();if((S.localMode||clusterScope)&&S.fit){frameLocalNodes(1);return}fitBounds();cameraTo(1,S.fit.x,S.fit.y)}
function world(clientX,clientY){const rect=svg.getBoundingClientRect(),v=svg.viewBox.baseVal;return {x:v.x+(clientX-rect.left)*v.width/rect.width,y:v.y+(clientY-rect.top)*v.height/rect.height}}
function scaleAt(f,px,py){if(!S.cam)return;const z=cap(S.zoom*f,.45,Math.max(18,4.5*nativeZoom())),r=S.zoom/z;cameraTo(z,px+(S.cam.x-px)*r,py+(S.cam.y-py)*r);schedulePaint()}

function intersection(a,b){return Math.max(0,Math.min(a.x+a.w,b.x+b.w)-Math.max(a.x,b.x))*Math.max(0,Math.min(a.y+a.h,b.y+b.h)-Math.max(a.y,b.y))}
const labelCanvas=document.createElement('canvas').getContext('2d');
const labelFont="'Segoe UI',Arial,sans-serif";
const labelTextCache=new Map();
function nodeR(id){return resourceById[id]?12:papers[id]?rad(id)+2:groups.has(id)?10:methodGroups.has(id)?13:17}
function labelMetrics(id){
 if(labelTextCache.has(id))return labelTextCache.get(id);
 const p=papers[id],topic=topics.get(id),size=topic?17:p?15.5:15,weight=topic?650:500;
 labelCanvas.font=weight+' '+size+'px '+labelFont;
 function width(text){return labelCanvas.measureText(text).width}
 function wrapped(text,maxWidth){
  const lines=[];
  for(const word of text.split(/\s+/)){
   if(!lines.length||width(lines[lines.length-1]+' '+word)>maxWidth)lines.push(word);
   else lines[lines.length-1]+=' '+word;
  }
  return lines;
 }
 let lines;
 if(resourceById[id]){
  const resource=resourceById[id],caption=resourceTypes[resource.kind].single;
  const origin=resourceOrigin(resource,true);
  lines=[...wrapped(resource.resource,222),...wrapped(caption+(origin?' · '+origin:''),222)];
 }else if(p){
  const lab=D.paperLabels[id],blocks=[],limit=264;
  function addText(text,role,fontSize,fontWeight){
   labelCanvas.font=fontWeight+' '+fontSize+'px '+labelFont;
   for(const line of wrapped(text,limit))blocks.push({line,role,fontSize,fontWeight,w:width(line)});
  }
  addText(lab.title,'title',16,650);
  addText(p.cite,'author',14,500);
  labelCanvas.font='500 13.5px '+labelFont;
  let keywordLine='';
  for(const term of lab.displayKeywords){
   const next=keywordLine?keywordLine+' · '+term:term;
   if(keywordLine && width(next)>limit){addText(keywordLine,'keywords',13.5,500);keywordLine=term}
   else keywordLine=next;
  }
  if(keywordLine){
   const extra=lab.keywords.length-lab.displayKeywords.length;
   addText(keywordLine+(extra?'  +'+extra:''),'keywords',13.5,500);
  }
  const pad=5,dy=18.8;
  const result={lines:blocks.map(b=>b.line),blocks,size:16,weight:650,dy,pad,
    w:Math.ceil(Math.max(...blocks.map(b=>b.w)))+2*pad,h:Math.ceil(dy*blocks.length)+2*pad};
  labelTextCache.set(id,result);return result;
 }else if(topic){lines=wrapped(topic.name,255)}
 else if(methodGroups.has(id)){lines=wrapped(methodGroups.get(id).name,228)}
 else{lines=wrapped(groups.get(id).name,206)}
 const dy=size*1.23,pad=5;
 const result={lines,size,weight,dy,pad,w:Math.ceil(Math.max(...lines.map(width)))+pad*2,h:Math.ceil(dy*lines.length)+pad*2};
 labelTextCache.set(id,result);return result;
}
function clipLength(x,y,endX,endY,box){
 // Clip the straight connection to a proposed text rectangle.
 const dx=endX-x,dy=endY-y;
 let lo=0,hi=1;
 for(const [start,delta,min,max] of [[x,dx,box.x,box.x+box.w],[y,dy,box.y,box.y+box.h]]){
  if(Math.abs(delta)<1e-8){if(start<min||start>max)return 0;continue}
  const a=(min-start)/delta,b=(max-start)/delta;
  lo=Math.max(lo,Math.min(a,b));hi=Math.min(hi,Math.max(a,b));
  if(lo>=hi)return 0;
 }
 return (hi-lo)*Math.hypot(dx,dy);
}
let previousLabels='',storedLabels=new Map();
// Anchor every local view to the same world point as its centre in the main map.
// The extra room around each row comes from its actual multiline publication label.
// Keep the actual title box and marker within a reserved cell in each thematic ellipse.
const neighborEllipseMaps=new WeakMap();

function compactThemeMap(anchor,paths,source,links){
 // Radial neighbourhood: the selection sits in the centre and every further step lies on the next ring.
 // The rings are rounded rectangles (superellipses) whose width follows the shape of the map window.
 // Each topic cluster owns its own angular range, labels point outwards, and every node is pushed along
 // its ring until its marker and label touch nothing else. The arrows therefore run straight from the centre.
 const EXP=.5,TAU=2*Math.PI,cells=new Map(),boxes=new Map(),regions=new Map(),entry=new Map();
 const NODE_GAP=9,BAND_PAD=13,CLUSTER_GAP=18;
 const centre=source.get(anchor);
 let maxD=0;
 for(const [id,p] of paths){
  const key=clusterOf(id),q={id,p,d:p.d,m:labelMetrics(id),r:nodeR(id),region:key};
  entry.set(id,q);maxD=Math.max(maxD,p.d);
  if(id!==anchor){if(!regions.has(key))regions.set(key,{...clusterInfo(id),entries:[]});regions.get(key).entries.push(q)}
 }
 // Share each thematic sector between two layers even at one connection step.
 let innerCount=0,outerCount=0;
 for(const group of regions.values()){
  const items=group.entries.slice().sort((a,b)=>a.p.d-b.p.d||relationRank(a.p.t)-relationRank(b.p.t)||orderPapers(a.id,b.id));
  const n=Math.floor(items.length/2)+(items.length%2&&innerCount<=outerCount?1:0);
  items.forEach((item,i)=>{item.d=i<n?1:2});
  innerCount+=n;outerCount+=items.length-n;
 }
 maxD=outerCount?2:innerCount?1:0;
 const aq=entry.get(anchor),anchorBox={x:centre.x+aq.r+12,y:centre.y-aq.m.h/2,w:aq.m.w,h:aq.m.h};
 const anchorFull={x:centre.x-aq.r,y:Math.min(centre.y-aq.r,anchorBox.y),w:aq.r*2+12+aq.m.w,h:Math.max(2*aq.r,aq.m.h)};
 cells.set(anchor,{x:centre.x,y:centre.y});
 boxes.set(anchor,{...aq.m,visible:true,noObstacle:true,box:anchorBox});
 const finish=()=>{neighborEllipseMaps.set(cells,{regions,boxes,aspect:viewport().w/viewport().h,layers:new Map([...entry].map(([id,q])=>[id,{theme:q.region,distance:q.p.d,row:q.d}])),initial:new Map([...cells].map(([id,p])=>[id,{...p}]))});return cells};
 if(entry.size===1)return finish();
 const hasChild=new Set();for(const [id,p] of paths)if(id!==anchor&&p.parent&&p.parent!==anchor)hasChild.add(p.parent);
 const adj=new Map([...entry.keys()].map(id=>[id,new Set()]));
 for(const e of links||[])if(entry.has(e.a)&&entry.has(e.b)&&e.a!==e.b){adj.get(e.a).add(e.b);adj.get(e.b).add(e.a)}
 const rings=[];for(let d=1;d<=maxD;d++)rings[d]=[...entry.values()].filter(q=>q.id!==anchor&&q.d===d);
 const maxH=Math.max(...[...entry.values()].map(q=>Math.max(q.m.h,2*q.r)));
 const maxW=Math.max(...[...entry.values()].map(q=>q.m.w+q.r+12));
 // ring geometry: unit superellipse sampled by arc length s
 function makeRing(SX){
  const f=u=>Math.sign(u)*Math.pow(Math.abs(u),EXP),M=1440,unit=[],cum=[0];
  for(let i=0;i<=M;i++){const t=i/M*TAU;unit.push([SX*f(Math.cos(t)),f(Math.sin(t))])}
  for(let i=1;i<=M;i++)cum.push(cum[i-1]+Math.hypot(unit[i][0]-unit[i-1][0],unit[i][1]-unit[i-1][1]));
  const L=cum[M];
  function sample(s){
   s=((s%L)+L)%L;let lo=0,hi=M;
   while(hi-lo>1){const mid=(lo+hi)>>1;if(cum[mid]<=s)lo=mid;else hi=mid}
   const k=(s-cum[lo])/Math.max(1e-9,cum[hi]-cum[lo]),a=unit[lo],b=unit[hi],len=Math.hypot(b[0]-a[0],b[1]-a[1])||1;
   return {x:a[0]+(b[0]-a[0])*k,y:a[1]+(b[1]-a[1])*k,tx:(b[0]-a[0])/len,ty:(b[1]-a[1])/len};
  }
  function locate(x,y){
   const dx=(x-centre.x)/SX,dy=y-centre.y,rho=Math.pow(Math.pow(Math.abs(dx),1/EXP)+Math.pow(Math.abs(dy),1/EXP),EXP)||1e-9;
   const c=Math.sign(dx)*Math.pow(Math.abs(dx)/rho,1/EXP),sn=Math.sign(dy)*Math.pow(Math.abs(dy)/rho,1/EXP);
   let t=Math.atan2(sn,c);if(t<0)t+=TAU;
   const i=Math.min(M-1,Math.floor(t/TAU*M)),k=t/TAU*M-i;
   return {rho,s:cum[i]+(cum[i+1]-cum[i])*k};
  }
  const wrap=s=>{s=(s+L/2)%L;if(s<0)s+=L;return s-L/2};
  return {SX,L,sample,locate,wrap,near:(s,mid)=>mid+wrap(s-mid)};
 }
 // Labels sit beside the marker on the outer side. On the left and right sides, nodes with further steps
 // carry their label below the marker, so the arrows leaving outwards do not cross their own text.
 function orient(G,q,s){
  const u=G.sample(s),m=q.m,r=q.r,inner=hasChild.has(q.id)&&q.d<maxD;
  if(Math.abs(u.ty)>.6){
   // left and right sides: label outwards beside the marker, or below it when arrows continue outwards
   if(inner)return {x:-m.w/2,y:r+5,align:'middle'};
   return u.x>=0?{x:r+12,y:-m.h/2,align:'start'}:{x:-r-12-m.w,y:-m.h/2,align:'end'};
  }
  // top and bottom: label above or below the marker, so arrows to the neighbours on the same ring never cross it
  if(!inner)return u.y<0?{x:-m.w/2,y:-r-5-m.h,align:'middle'}:{x:-m.w/2,y:r+5,align:'middle'};
  return u.x>=0?{x:r+12,y:-m.h/2,align:'start'}:{x:-r-12-m.w,y:-m.h/2,align:'end'};
 }
 function geom(G,R,q,s){
  const u=G.sample(s),rho=R[q.d],x=centre.x+rho*u.x,y=centre.y+rho*u.y,b=orient(G,q,s),r=q.r;
  const lb={x:x+b.x,y:y+b.y,w:q.m.w,h:q.m.h};
  const l=Math.min(x-r,lb.x),t=Math.min(y-r,lb.y);
  return {x,y,s,align:b.align,lb,full:{x:l,y:t,w:Math.max(x+r,lb.x+lb.w)-l,h:Math.max(y+r,lb.y+lb.h)-t}};
 }
 const hit=(a,b,p)=>a.x<b.x+b.w+p&&b.x<a.x+a.w+p&&a.y<b.y+b.h+p&&b.y<a.y+a.h+p;
 function arcRange(G,box,ref,p){
  let lo=Infinity,hi=-Infinity;
  for(const [x,y] of [[box.x-p,box.y-p],[box.x+box.w+p,box.y-p],[box.x-p,box.y+box.h+p],[box.x+box.w+p,box.y+box.h+p]]){
   const a=G.near(G.locate(x,y).s,ref);lo=Math.min(lo,a);hi=Math.max(hi,a);
  }
  return [lo,hi];
 }
 // cyclic order of the clusters as in the main map (top row left to right, then the lower row back)
 const atlas=clusterAtlas.groups,allG=Object.values(atlas);
 const gx=allG.reduce((s,g)=>s+g.x,0)/allG.length,gy=allG.reduce((s,g)=>s+g.y,0)/allG.length;
 const dirAngle=k=>{let a=Math.atan2(atlas[k].y-gy,atlas[k].x-gx);if(a<0)a+=TAU;return a};
 const keys=[...regions.keys()].sort((a,b)=>dirAngle(a)-dirAngle(b));
 const order=new Map(keys.map(k=>{const lists=[];for(let d=1;d<=maxD;d++)lists[d]=rings[d].filter(q=>q.region===k)
  .sort((a,b)=>relationRank(a.p.t)-relationRank(b.p.t)||orderPapers(a.id,b.id));return [k,lists]}));
 // Smallest arc position at or after `from` where node q touches nothing it must avoid.
 function fit(G,R,q,from,start,avoid){
  const ok=s=>{const g=geom(G,R,q,s);
   if(arcRange(G,g.full,s,BAND_PAD+2)[0]<start)return null;
   if(hit(g.full,anchorFull,NODE_GAP+4))return null;
   for(const o of avoid)if(hit(g.full,o,NODE_GAP))return null;
   return g};
  let g=ok(from);if(g)return g;
  let step=4/R[q.d],good=null,bad=from;
  for(let i=0;i<40;i++){const s=from+step;const t=ok(s);if(t){good=t;break}bad=s;step*=1.6}
  if(!good)return geom(G,R,q,from+step);
  for(let i=0;i<9;i++){const m=(bad+good.s)/2,t=ok(m);if(t)good=t;else bad=m}
  return good;
 }
 // Pack one cluster: every ring starts at the cluster start; extra spacing spreads a ring over `span`.
 function packCluster(G,R,k,start,spread,span){
  const lists=order.get(k),placed=[],ends=[];let end=start;
  for(let d=1;d<=maxD;d++){
   const list=lists[d];if(!list.length)continue;
   const below=placed.map(g=>g.full);
   const run=extra=>{const out=[];let from=start+extra/2;
    for(const q of list){const g=fit(G,R,q,from,start,below.concat(out.slice(-4).map(o=>o.full)));g.q=q;out.push(g);from=g.s+extra}
    const e=Math.max(...out.map(g=>arcRange(G,g.full,g.s,BAND_PAD+2)[1]));return {out,e}};
   let r=run(spread);
   if(span!==undefined&&r.e<start+span-1e-4){
    // spread this ring over the whole range of its cluster
    let lo=spread,hi=spread+span;
    for(let i=0;i<14;i++){const m=(lo+hi)/2,t=run(m);if(t.e<=start+span)lo=m,r=t;else hi=m}
   }
   placed.push(...r.out);ends.push(r.e);end=Math.max(end,r.e);
  }
  return {placed,end};
 }
 // Walk round the ring from the free stretch beside the anchor label.
 function walk(G,R,rho1,rot,spread,spans){
  const gapHalf=(aq.m.h/2+20)/rho1;let cursor=gapHalf;const out=new Map();
  for(let i=0;i<keys.length;i++){
   const k=keys[(i+rot)%keys.length],start=cursor+(CLUSTER_GAP+1.5*spread*rho1)/rho1;
   const c=packCluster(G,R,k,start,spread,spans?spans.get(k):undefined);
   out.set(k,{...c,start});cursor=c.end;
  }
  return {clusters:out,end:cursor,limit:G.L-gapHalf};
 }
 function radiiFor(SX,rho1){
  const out=[0,rho1];
  for(let d=2;d<=maxD;d++)out[d]=out[d-1]+Math.max(130,...rings[d-1].map(q=>Math.max((q.r+12+q.m.w+60)/SX,q.m.h/2+q.r+60)));
  return out;
 }
 const vw=Math.max(320,svg.clientWidth||1200),vh=Math.max(240,svg.clientHeight||600);
 // For each ring width: the smallest first ring on which all clusters fit (bisection), then the scale it allows.
 function plan(SX){
  const G=makeRing(SX);
  const homeS=k=>G.locate(centre.x+Math.cos(dirAngle(k)),centre.y+Math.sin(dirAngle(k))).s;
  const gapOf=rho1=>(aq.m.h/2+20)/rho1;
  const costOf=(w,rho1)=>{const g=gapOf(rho1),scale=(w.limit-g)/Math.max(1e-6,w.end-g);let cost=0;
   for(const [k,c] of w.clusters){const mid=g+((c.start+c.end)/2-g)*scale;cost+=G.wrap(mid-homeS(k))**2}return cost};
  // grow the first ring until some rotation fits, pick the rotation closest to the main map, then shrink by bisection
  let hi=Math.max(110,aq.r+maxH*.8),rotBest=null;
  for(let i=0;i<16&&rotBest===null;i++){
   const R=radiiFor(SX,hi);let best=null;
   for(let rot=0;rot<keys.length;rot++){const w=walk(G,R,hi,rot,0);if(w.end<=w.limit){const c=costOf(w,hi);if(!best||c<best.c)best={c,rot}}}
   if(best)rotBest=best.rot;else hi*=1.45;
  }
  if(rotBest===null)return null;
  let lo=hi/1.45;
  if(lo<Math.max(110,aq.r+maxH*.8))lo=Math.max(80,aq.r+maxH*.5);
  for(let i=0;i<9;i++){const m=(lo+hi)/2,w=walk(G,radiiFor(SX,m),m,rotBest,0);if(w.end<=w.limit)hi=m;else lo=m}
  const res={R:radiiFor(SX,hi),rot:rotBest};
  const rho1=hi,outer=res.R[maxD],w=2*(SX*outer+maxW+50),h=2*(outer+maxH/2+70);
  return {G,R:res.R,rho1,rot:res.rot,SX,zoom:Math.min(vw/w,vh/h)};
 }
 let P=null;
 const widths=entry.size>140?[1.3,1.9,2.6]:[1,1.3,1.6,1.9,2.3,2.7,3.2];
 for(const SX of widths){const c=plan(SX);if(c&&(!P||c.zoom>P.zoom*1.02))P=c}
 if(!P){const G=makeRing(1.6);P={G,R:radiiFor(1.6,400),rho1:400,rot:0,SX:1.6}}
 const {G,R,rho1,rot}=P;
 // Final layout: the spare arc is shared out evenly (bisection on the extra spacing);
 // between rounds the nodes of each ring are reordered by the positions of the nodes they link to.
 function layout(){
  let lo=0,hi=G.L/Math.max(1,entry.size),best=walk(G,R,rho1,rot,0);
  for(let i=0;i<13;i++){const m=(lo+hi)/2,w=walk(G,R,rho1,rot,m);if(w.end<=w.limit){lo=m;best=w}else hi=m}
  const spans=new Map([...best.clusters].map(([k,c])=>[k,c.end-c.start]));
  const full=walk(G,R,rho1,rot,lo,spans);
  return full.end<=full.limit?full:best;
 }
 let result=layout();
 for(let round=0;round<2;round++){
  const at=new Map();for(const c of result.clusters.values())for(const g of c.placed)at.set(g.q.id,g.s);
  for(const k of keys){const lists=order.get(k);
   for(let d=1;d<=maxD;d++){
    const key=new Map(lists[d].map(q=>{const own=at.get(q.id);let sum=0,w=0;
     for(const o of adj.get(q.id)){if(o===anchor||!at.has(o))continue;const wt=entry.get(o).d===d?1:1.6;sum+=wt*G.wrap(at.get(o)-own);w+=wt}
     return [q.id,own+(w?sum/(w+.6):0)]}));
    lists[d].sort((a,b)=>key.get(a.id)-key.get(b.id));
   }}
  const next=layout();if(next.end<=next.limit)result=next;
 }
 for(const c of result.clusters.values())for(const g of c.placed){
  cells.set(g.q.id,{x:g.x,y:g.y});
  boxes.set(g.q.id,{...g.q.m,visible:true,align:g.align,box:g.lb});
 }
 // The selection's own label goes to the side that the fewest arrows cross.
 {
  const m=aq.m,r=aq.r,cx=centre.x,cy=centre.y,ends=[...cells].filter(([id])=>id!==anchor&&paths.get(id).d===1).map(([,p])=>p);
  const options=[{x:cx+r+12,y:cy-m.h/2,align:'start'},{x:cx-r-12-m.w,y:cy-m.h/2,align:'end'},
   {x:cx-m.w/2,y:cy-r-6-m.h,align:'middle'},{x:cx-m.w/2,y:cy+r+6,align:'middle'}];
  const crosses=(b,p)=>{const x0=b.x+2,x1=b.x+b.w-2,y0=b.y+2,y1=b.y+b.h-2;let lo=0,hi=1;
   for(const [o,dd,a0,a1] of [[cx,p.x-cx,x0,x1],[cy,p.y-cy,y0,y1]]){if(Math.abs(dd)<1e-9){if(o<a0||o>a1)return false;continue}
    const t0=(a0-o)/dd,t1=(a1-o)/dd;lo=Math.max(lo,Math.min(t0,t1));hi=Math.min(hi,Math.max(t0,t1))}return lo<hi};
  const others=[...boxes].filter(([id])=>id!==anchor).map(([,b])=>b.box);
  let best=null;
  options.forEach((o,i)=>{const b={x:o.x,y:o.y,w:m.w,h:m.h};
   const n=ends.filter(p=>crosses(b,p)).length+(others.some(x=>hit(b,x,4))?100:0)+i*.01;
   if(!best||n<best.n)best={n,b,align:o.align}});
  boxes.set(anchor,{...m,visible:true,noObstacle:true,align:best.align,box:best.b});
 }
 // Theme areas: a band along the ring that follows the silhouette of each cluster's markers and labels.
 // The angular ranges of the clusters are disjoint by construction, so the bands do not overlap.
 const inner=Math.max(aq.r+30,rho1-maxH/2-30);
 function rayHit(u,b){
  let lo=0,hi=Infinity;
  for(const [dd,a0,a1] of [[u.x,b.x-centre.x,b.x+b.w-centre.x],[u.y,b.y-centre.y,b.y+b.h-centre.y]]){
   if(Math.abs(dd)<1e-9){if(0<a0||0>a1)return null;continue}
   const t0=a0/dd,t1=a1/dd;lo=Math.max(lo,Math.min(t0,t1));hi=Math.min(hi,Math.max(t0,t1));
  }
  return lo<=hi?[lo,hi]:null;
 }
 for(const [k,region] of regions){
  const c=result.clusters.get(k),shapes=[];if(!c||!c.placed.length)continue;
  const mid=(c.start+c.end)/2;let lo=Infinity,hi=-Infinity;
  for(const g of c.placed){
   const r=g.q.r;
   for(const box of [{x:g.x-r-BAND_PAD,y:g.y-r-BAND_PAD,w:2*r+2*BAND_PAD,h:2*r+2*BAND_PAD},{x:g.lb.x-BAND_PAD,y:g.lb.y-BAND_PAD,w:g.lb.w+2*BAND_PAD,h:g.lb.h+2*BAND_PAD}]){
    shapes.push(box);const a=arcRange(G,box,mid,0);lo=Math.min(lo,a[0]);hi=Math.max(hi,a[1]);
   }
  }
  const n=Math.max(18,Math.ceil((hi-lo)*rho1/10)),ro=[],ri=[];
  for(let i=0;i<=n;i++){
   const u=G.sample(lo+(hi-lo)*i/n);let o=null,iN=null;
   for(const b of shapes){const h=rayHit(u,b);if(h){o=o===null?h[1]:Math.max(o,h[1]);iN=iN===null?h[0]:Math.min(iN,h[0])}}
   ro.push(o);ri.push(iN);
  }
  const fill=arr=>{const idx=arr.map((v,i)=>v===null?-1:i).filter(i=>i>=0);
   if(!idx.length)return arr.map(()=>R[1]);
   return arr.map((v,i)=>{if(v!==null)return v;const a=idx.filter(j=>j<i).pop(),b=idx.find(j=>j>i);
    if(a===undefined)return arr[b];if(b===undefined)return arr[a];return arr[a]+(arr[b]-arr[a])*(i-a)/(b-a)})};
  let O=fill(ro),I=fill(ri).map(v=>Math.max(inner,v));
  const soften=(arr,pick)=>arr.map((_,i)=>pick(...arr.slice(Math.max(0,i-3),i+4)));
  const mean=(...w)=>w.reduce((x,y)=>x+y,0)/w.length;
  O=soften(soften(O,Math.max),mean);I=soften(soften(I,Math.min),mean);
  const outerLine=[],innerLine=[];
  for(let i=0;i<=n;i++){const u=G.sample(lo+(hi-lo)*i/n);outerLine.push([u.x*O[i],u.y*O[i]]);innerLine.push([u.x*I[i],u.y*I[i]])}
  const mi=Math.round(n/2),am=lo+(hi-lo)*mi/n,u=G.sample(am);
  region.rx=220;region.ry=0;
  region.x=centre.x+u.x*(O[mi]+12)+(u.x>.8*G.SX?115:u.x<-.8*G.SX?-115:0);region.y=centre.y+u.y*(O[mi]+12)+(u.y>=0?2:-14);
  region.fx=centre.x-region.x;region.fy=centre.y-region.y;
  region.sector={outer:outerLine,inner:innerLine.reverse()};
  region.sid=[lo,hi,n,O[0],I[0],G.SX].map(v=>(+v).toFixed(3)).join(',');
 }
 return finish();
}
function sectorPath(c){
 if(c.localIsland){
  const orgX=c.x+c.fx,orgY=c.y+c.fy,points=c.sector.outer;
  const cut=(p,n)=>{const dx=n[0]-p[0],dy=n[1]-p[1],len=Math.hypot(dx,dy)||1,t=Math.min(16/len,.25);return [orgX+p[0]+dx*t,orgY+p[1]+dy*t]};
  let path='';for(let i=0;i<points.length;i++){const p=points[i],a=cut(p,points[(i+points.length-1)%points.length]),b=cut(p,points[(i+1)%points.length]);
   path+=(i?'L':'M')+a.join(',')+'Q'+[orgX+p[0],orgY+p[1]].join(',')+' '+b.join(',');}
  return path+'Z';
 }
 const cx=c.x+c.fx,cy=c.y+c.fy,pts=c.sector.outer.concat(c.sector.inner);
 return 'M'+pts.map(p=>(cx+p[0]).toFixed(1)+' '+(cy+p[1]).toFixed(1)).join('L')+'Z';
}
function neighborEllipseLabels(nodes){
 const m=neighborEllipseMaps.get(coordinates);if(!m||m.boxes.size!==nodes.length)return null;
 // A manual drag moves its label along with its node and keeps all other labels stable.
 return new Map(nodes.map(n=>{
  const l=m.boxes.get(n.id),p=m.initial.get(n.id);
  return [n.id,{...l,box:{...l.box,x:l.box.x+n.x-p.x,y:l.box.y+n.y-p.y}}];
 }));
}
function showNeighborEllipse(anchor,coords){
 const key=$('#neighborOrbitKey'),m=coords&&neighborEllipseMaps.get(coords);
 key.hidden=!m;
 if(!m){if(key.firstChild)key.textContent='';return}
 let text='Die Auswahl steht in der Mitte. Die Nachbarn verteilen sich nach Thema auf einen inneren und einen äusseren Ring.';
 if(key.textContent!==text)key.textContent=text;
}

function labelPositions(nodes){
 if(mapLayoutMode==='radial'&&!(S.localMode&&S.localCompact))return radialLocations(nodes);
 if(mapLayoutMode==='clusters'&&!(S.localMode&&S.localCompact)){
  // Every natural cluster slot owns one aligned label. This keeps author lines
  // from growing into the next slot at tiny overview scales in Qt/Chromium.
  // A node at its build-time position takes the build-time label of the geometry, which keeps clear of every other:
  // its lines in the font of their roles (a work's title, citation and keywords).
  const metrics=clusterAtlas.labelMetrics;
  return new Map(nodes.map(n=>{
   const g=clusterAtlas.labels[n.id],q=clusterAtlas.positions[n.id];
   if(g&&q&&Math.abs(q[0]-n.x)<.5&&Math.abs(q[1]-n.y)<.5){
    const [x0,y0,x1,y1]=g.box,box={x:x0,y:y0,w:x1-x0,h:y1-y0},first=metrics[g.roles[0]];
    const blocks=g.lines.map((line,j)=>({line,role:g.roles[j],fontSize:metrics[g.roles[j]].font_size,fontWeight:['title','question'].includes(g.roles[j])?650:500}));
    return [n.id,{lines:g.lines,blocks,size:first.font_size,weight:blocks[0].fontWeight,dy:first.line_height,pad:first.halo,w:box.w,h:box.h,visible:true,box,geometry:true}];
   }
   const m=labelMetrics(n.id);
   return [n.id,{...m,visible:true,box:{x:n.x+nodeR(n.id)+52,y:n.y-14,w:m.w,h:m.h}}];
  }));
 }
 const local=neighborEllipseLabels(nodes);if(local)return local;
 const signature=nodes.map(n=>[n.id,n.x,n.y].join('/')).join(',')+'#'+scene.edges.map(e=>e.id).join(',');
 if(previousLabels===signature)return storedLabels;
 const circles=nodes.map(n=>({x:n.x-nodeR(n.id)-16,y:n.y-nodeR(n.id)-16,w:2*(nodeR(n.id)+16),h:2*(nodeR(n.id)+16)}));
 const points=new Map(nodes.map(n=>[n.id,n]));
 const chords=scene.edges.map(e=>[points.get(e.a),points.get(e.b)]).filter(([a,b])=>a&&b);
 const counts=new Map(nodes.map(n=>[n.id,0]));for(const [a,b] of chords){counts.set(a.id,counts.get(a.id)+1);counts.set(b.id,counts.get(b.id)+1)}
 // Busy nodes choose an open sector first. Positions are stable as the user zooms.
 const ordered=nodes.slice().sort((a,b)=>counts.get(b.id)-counts.get(a.id)||a.id.localeCompare(b.id)),placed=new Map(),used=[];
 const angles=[0,8,12,4,14,2,10,6,15,1,9,7,11,13,3,5];
 for(const n of ordered){
  const met=labelMetrics(n.id),w=met.w,h=met.h;
  const margin=Math.ceil(Math.hypot(w,h))+92;
  const nearby=b=>b.x<=n.x+margin&&b.x+b.w>=n.x-margin&&b.y<=n.y+margin&&b.y+b.h>=n.y-margin;
  const boxes=circles.filter(nearby).concat(used.filter(nearby));
  const wires=chords.filter(([a,b])=>Math.max(a.x,b.x)>=n.x-margin&&Math.min(a.x,b.x)<=n.x+margin&&Math.max(a.y,b.y)>=n.y-margin&&Math.min(a.y,b.y)<=n.y+margin);
  let best=null,minCost=Infinity;
  for(const extraGap of [0,20,45]){
   let fits=false;
   for(let j=0;j<angles.length;j++){
    const angle=angles[j]*Math.PI/8,dx=Math.cos(angle),dy=Math.sin(angle),gap=nodeR(n.id)+16+extraGap;
    // Move the nearest rectangle edge far enough from the dot to leave room for arrowheads.
    const offset=Math.min((w/2+gap)/(Math.abs(dx)||1e-12),(h/2+gap)/(Math.abs(dy)||1e-12));
    const b={x:n.x+dx*offset-w/2,y:n.y+dy*offset-h/2,w,h};
    const overlap=boxes.reduce((sum,o)=>sum+intersection(b,o),0);
    if(!overlap)fits=true;
    let cost=overlap?1e7+overlap*1e3:0;
    cost+=extraGap*2+j*.14;
    const expanded={x:b.x-5,y:b.y-5,w:w+10,h:h+10};
    for(const [a,v] of wires){
     const len=clipLength(a.x,a.y,v.x,v.y,expanded);
     if(len)cost+=(len+11)*((a===n||v===n)?5:.29);
    }
    if(cost<minCost){minCost=cost;best=b}
   }
   if(fits)break;
  }
  used.push(best);placed.set(n.id,{...met,visible:true,box:best});
 }
 previousLabels=signature;storedLabels=placed;return placed;
}
function marker(t){return directional(t)?' marker-end="url(#tip-'+t+')"':''}
function nodeShape(n,r,shape){
 const spec=Object.values(resourceTypes).find(v=>v.shape===shape);
 if(spec){
  const coords=Array.from({length:spec.sides},(_,i)=>{const a=spec.angle+i*2*Math.PI/spec.sides;return [n.x+r*Math.cos(a),n.y+r*Math.sin(a)].join(',')});
  return '<path class="nshape" d="M'+coords.join('L')+'Z"';
 }
 if(shape==='circle')return '<circle class="nshape" cx="'+n.x+'" cy="'+n.y+'" r="'+r+'"';
 if(shape==='methodGroupBox')return '<rect class="nshape" x="'+(n.x-r)+'" y="'+(n.y-.71*r)+'" width="'+2*r+'" height="'+1.42*r+'" rx="'+.22*r+'"';
 if(shape==='diamond')return '<path class="nshape" d="M'+n.x+' '+(n.y-r)+'l'+r+' '+r+' -'+r+' '+r+' -'+r+' -'+r+'Z"';
 const points=Array.from({length:6},(_,i)=>{const a=i*Math.PI/3;return [n.x+r*Math.cos(a),n.y+r*Math.sin(a)].join(',')});
 return '<path class="nshape" d="M'+points.join('L')+'Z"';
}
function shapeOf(id){return resourceById[id]?resourceTypes[resourceById[id].kind].shape:papers[id]?'circle':groups.has(id)?'diamond':methodGroups.has(id)?'methodGroupBox':'hexagon'}
function diagramNodes(){
 const scale=physicalScale();
 return scene.nodes.map(n=>{
  const id=n.id,g=groups.get(id),m=methodGroups.get(id),p=papers[id],t=topics.get(id),focus=id===S.sel,lab=scene.labelMap.get(id),r=nodeR(id),stat=p&&statusInfo[paperStatus(id)];
  const count=g?groupPaperCount(g):0;
  const title=resourceById[id]?[resourceById[id].resource,stat.single,resourceById[id].description].filter(Boolean).join(' · '):p?[D.paperLabels[id].title,tierStatus['tier'+D.paperTiers[id]]?.text,p.cite,p.title,D.paperLabels[id].keywords.join(' · '),paperTags(id).join(' · ')].filter(Boolean).join(' · '):g?g.name+' · '+count+' '+(count===1?'Arbeit':'Arbeiten'):m?'Methodengruppe · '+m.name:[topicLabel(t.type),t.name,questionText(t)].filter(Boolean).join(' · ');
  const spans=lab.lines.map((line,j)=>'<tspan '+(lab.geometry?'data-budget="'+(lab.w-2*lab.pad)+'" ':'')+(lab.blocks?'data-label-role="'+lab.blocks[j].role+'" font-size="'+lab.blocks[j].fontSize+'" font-weight="'+lab.blocks[j].fontWeight+'" ':'')+'x="'+(lab.align==='end'?lab.box.x+lab.w-lab.pad:lab.align==='middle'?lab.box.x+lab.w/2:lab.box.x+lab.pad)+'" y="'+(lab.box.y+lab.pad+lab.size+j*lab.dy)+'">'+esc(line)+'</tspan>').join('');
  const fill=t?'var(--graph-topic-fill)':m?'var(--graph-method-fill)':g?'var(--graph-approach-fill)':stat.fill,stroke=t?'var(--graph-topic-line)':m?'var(--graph-method-line)':g?'var(--graph-approach-line)':stat.stroke,ink=t?'var(--graph-topic-ink)':m?'var(--graph-method-ink)':g?'var(--graph-approach-ink)':stat.ink||'var(--graph-paper-ink)';
  const meta=p?' data-status="'+esc(paperStatus(id))+'" data-tags="'+esc(paperTags(id).join('|'))+'"':t?' data-topic-type="'+esc(t.type)+'"':'';
  const categoryKey=t?'topic':p?paperStatus(id):'';
  const tier=p&&!resourceById[id]?D.paperTiers[id]:null;
  const ring=tierStatus['tier'+tier]?.index; // the first two tiers keep a ring under the year colours
  const ringR=r+Math.min(18,1.8/scale),turn=2*Math.PI*ringR*scale,dash=turn/Math.max(6,Math.round(turn/4.6)); // whole dashes, at least six, in screen pixels
  const yearTierRing=S.paperColorMode==='year'&&ring<2?
   '<circle class="yearTierRing" aria-hidden="true" pointer-events="none" data-tier="'+esc(tier)+'" cx="'+n.x+'" cy="'+n.y+'" r="'+ringR+'" fill="none" stroke="'+tierStatus['tier'+tier].stroke+'" stroke-width="1.55" '+(ring===1?'stroke-dasharray="'+.6*dash+' '+.4*dash+'" ':'')+'vector-effect="non-scaling-stroke"/>':'';
  const categoryMark=r*scale>=6?nodeCategoryMark(categoryKey,n.x,n.y,r,lacksPdf(id)&&stat.ink):'';
  const selectionRing=focus?'<circle cx="'+n.x+'" cy="'+n.y+'" class="selectionRing" r="'+(r+Math.max(4,2.8/scale))+'" fill="none" stroke="var(--graph-selection)" stroke-width="1.65" vector-effect="non-scaling-stroke"/>':'';
  // The label comes first, so the halo behind its text never covers its own node's shape or rings.
  const label='<rect class="labelhit" x="'+lab.box.x+'" y="'+lab.box.y+'" width="'+lab.w+'" height="'+lab.h+'" fill="transparent"/><text class="nlabel"'+(lab.align==='end'?' text-anchor="end"':lab.align==='middle'?' text-anchor="middle"':'')+' fill="'+ink+'" font-size="'+lab.size+'" font-weight="'+lab.weight+'">'+spans+'</text>';
  return '<g class="node '+(focus?'active':'')+'"'+(facetOutsideId===id?' data-filter-exception="true"':'')+' data-id="'+esc(id)+'" data-node="'+esc(id)+'" data-kind="'+(t?'topic':m?'methodGroup':g?'approach':resourceById[id]?'resource':'paper')+'"'+meta+' role="button" tabindex="0" aria-label="'+esc(title+' · '+degreeText(nodeDegrees(id)))+'" aria-pressed="'+focus+'"><title>'+esc(title)+' · '+esc(degreeText(nodeDegrees(id)))+'</title>'+label+selectionRing+yearTierRing+
   '<circle fill="transparent" cx="'+n.x+'" cy="'+n.y+'" r="'+Math.max(r+3,5.1/scale)+'"/>'+nodeShape(n,r,shapeOf(id))+' fill="'+fill+'"'+paleDisc(id,fill)+' stroke="'+stroke+'"/>'+categoryMark+'</g>';
 }).join('');
}
let pathEls=new Map(),nodeEls=new Map(),wireCache=new Map(),lastGeometry='';
const mainWireHistory={clusters:new Map(),radial:new Map()};
function wireGeometry(){
 const signature=scene.nodes.map(n=>{const lb=scene.labelMap.get(n.id);return n.id+'/'+n.x.toFixed(1)+'/'+n.y.toFixed(1)+'/'+[lb.box.x,lb.box.y,lb.box.w,lb.box.h].map(x=>x.toFixed(1)).join(',')}).join(',')+'#'+scene.edges.map(e=>e.id+'/'+e.t).join(',');
 if(signature===lastGeometry){scene.wires=scene.edges.map(e=>({e,route:wireCache.get(e.id)}));return false}
 if(mapLayoutMode==='clusters'&&!S.localMode){const baked=bakedWires();if(baked){wireCache=baked;scene.wires=scene.edges.map(e=>({e,route:wireCache.get(e.id)}));lastGeometry=signature;return true}}
 if(S.localMode&&S.localCompact){const r2=r2CompactWires();if(r2){wireCache=r2;scene.wires=scene.edges.map(e=>({e,route:wireCache.get(e.id)}));lastGeometry=signature;return true}}
 const modeRoutes=mainWireHistory[mapLayoutMode];
 if(!S.localMode&&modeRoutes.has(signature)){
  wireCache=modeRoutes.get(signature);scene.wires=scene.edges.map(e=>({e,route:wireCache.get(e.id)}));lastGeometry=signature;return true;
 }
 const obstacle=scene.nodes.map(n=>{const lb=scene.labelMap.get(n.id);return {id:n.id,x:n.x,y:n.y,r:nodeR(n.id),shape:shapeOf(n.id),box:lb.noObstacle?null:lb.box}}),byId=new Map(obstacle.map(n=>[n.id,n]));
 if(NetLayout.prepare)NetLayout.prepare(obstacle,scene.edges);
 wireCache=new Map();
 scene.wires=scene.edges.map(e=>{const route=NetLayout.route(byId.get(e.a),byId.get(e.b),obstacle,{id:e.id,radial:mapLayoutMode==="radial"&&!S.localMode&&scene.nodes.length>70});wireCache.set(e.id,route);return {e,route}});
 if(!S.localMode){
  if(modeRoutes.size>=4)modeRoutes.delete(modeRoutes.keys().next().value);
  modeRoutes.set(signature,wireCache);
 }
 lastGeometry=signature;return true;
}
function drawPaths(){
 $('#paths').innerHTML=scene.wires.map(({e,route})=>'<path class="netedge" data-id="'+esc(e.id)+'" data-from="'+esc(e.a)+'" data-to="'+esc(e.b)+'" data-rel="'+e.t+'" d="'+route.d+'" fill="none" stroke="'+kind[e.t].c+'"'+(kind[e.t].d?' stroke-dasharray="'+kind[e.t].d+'"':'')+marker(e.t)+'/>').join('');
 $('#wires').innerHTML=scene.wires.map(({e,route})=>'<path class="link-hit" data-edge="'+esc(e.id)+'" d="'+route.d+'" fill="none" stroke="transparent" stroke-width="11" pointer-events="stroke"/>').join('');
 pathEls=new Map(Array.from($('#paths').children).map(el=>[el.dataset.id,el]));
}
const EDGE_REST=.8; // resting edges a fifth quieter than their base (here and in the cluster map's weight strengths); a selection's emphasis and dimming keep their values
function highlight(){
 const chosen=S.hover||S.sel,edgeFocus=S.hoverEdge||S.edge,direct=scene.edges.find(e=>e.id===edgeFocus),near=new Set(),lit=new Set();
 if(chosen)lit.add(chosen);

 for(const e of scene.edges)if(e.id===edgeFocus||(!edgeFocus&&chosen&&(e.a===chosen||e.b===chosen))){near.add(e.id);lit.add(e.a);lit.add(e.b)}
 const active=Boolean(direct||chosen),scale=physicalScale(),small=scale<.48;
 for(const w of scene.wires){const el=pathEls.get(w.e.id),t=w.e.t,strong=near.has(w.e.id);if(!el)continue;
  const quietLiterature=mapLayoutMode==='radial'&&!S.localMode&&['cites','compares','extends'].includes(t);
  const base=quietLiterature?.065:t==='task'?.75:t==='belongs'?.41:t==='cites'?.24:t==='extends'||t==='compares'?.32:.5;
  el.style.opacity=active?(strong?1:S.localMode&&!edgeFocus?Math.max(.28,base):.075):EDGE_REST*base;
  el.setAttribute('stroke-width',strong?Math.max(2.8,1.6/scale):t==='belongs'||t==='cites'?(small?1.8:1.3):2.0);
 }
 for(const n of scene.nodes){const el=nodeEls.get(n.id);if(!el)continue;el.style.opacity=active&&!lit.has(n.id)&&(!S.localMode||edgeFocus)?.60:1;
 }
 const note=direct?sentence(direct):chosen?longName(chosen):'';
 const go=Boolean((S.sel||S.edge)&&(!S.hover||S.hover===S.sel)&&(!S.hoverEdge||S.hoverEdge===S.edge));
 $('#readout').innerHTML=esc(note)+(chosen&&chosen===facetOutsideId&&!direct?' · ausserhalb der Filter':'')+(chosen&&!direct?nodeDegreeMarkup(chosen):'')+(go?' <button class="jumpDetail" data-show-detail>Details</button>':'');showLegendEmphasis();if(S.localMode&&S.localCompact)drawClusterRegions();
}
function paintNetwork(){
 if($('#panel').classList.contains('archActive')){legendOnly();renderArchitecture();return}
 if(typeof edgeTooltip!=='undefined'&&tipEdge)cancelEdgeTip();
 makeScene();if(!S.fit)fitAll();scene.labelMap=labelPositions(scene.nodes);const changed=wireGeometry();if(changed)drawPaths();if(S.localCompact&&typeof showNeighborEllipse==='function')showNeighborEllipse(S.localAnchor,localPositions);
 $('#nodes').innerHTML=diagramNodes();
 for(const span of $('#nodes').querySelectorAll('tspan[data-budget]'))if(span.getComputedTextLength()>Number(span.dataset.budget)){span.setAttribute('textLength',span.dataset.budget);span.setAttribute('lengthAdjust','spacingAndGlyphs')}
 nodeEls=new Map(Array.from($('#nodes').children).map(el=>[el.dataset.id,el]));applyCamera();legendOnly();highlight();
 const matchedNodes=facetOutsideId?scene.nodes.filter(n=>n.id!==facetOutsideId):scene.nodes;
 const nt=matchedNodes.filter(n=>topics.has(n.id)).length;
 const np=matchedNodes.filter(n=>papers[n.id]&&!resourceById[n.id]).length,nr=matchedNodes.filter(n=>resourceById[n.id]).length,ng=matchedNodes.filter(n=>groups.has(n.id)).length,ne=scene.edges.filter(e=>papers[e.a]&&papers[e.b]&&!e.resourceId).length;
 const nm=matchedNodes.filter(n=>methodGroups.has(n.id)).length;
 const totals=[[nt,'Leitfrage','Leitfragen'],[nm,'Methodengruppe','Methodengruppen'],[ng,'Baustein','Bausteine'],
  [np,'Arbeit','Arbeiten'],[nr,'Ressource','Ressourcen'],[ne,'Literaturverbindung','Literaturverbindungen']];
 const used=[topics.size,methodGroups.size,groups.size,1,D.resources.length,1]; // a kind the project does not use is not named
 $('#count').textContent=totals.filter((_,i)=>used[i]).map(([n,one,many])=>n+' '+(n===1?one:many)).join(' · ');
}
function schedulePaint(){if(paintRaf)return;paintRaf=requestAnimationFrame(()=>{paintRaf=0;paintNetwork()})}

const legendNodeKinds=['topic','methodGroup','approach',...periodKeys,...tierKeys,...activeResourceKinds];
const legendNodeText={topic:'Leitfragen',methodGroup:'Methodengruppen',approach:'Bausteine',...Object.fromEntries(activePeriods.map(p=>[p.key,p.label])),...Object.fromEntries(tierKeys.map(k=>[k,tierStatus[k].text])),...Object.fromEntries(Object.entries(resourceTypes).map(([k,r])=>[k,r.plural]))};
const legendNodeDescription={methodGroup:'Bündelt methodisch verwandte Bausteine einer Leitfrage.',topic:'Methodische Frage, die mehrere mögliche Lösungen zusammenfasst.',approach:'Methodisches Prinzip oder konkrete Umsetzung, die in der Literatur behandelt wird.',
 ...Object.fromEntries(activePeriods.map(p=>[p.key,'Publikationen mit Erscheinungsjahr '+p.label+'.'])),
 ...Object.fromEntries(tierKeys.map(k=>[k,(tierStatus[k].code?'Literaturstufe ':'')+tierStatus[k].text+'.'])),
 ...Object.fromEntries(Object.entries(resourceTypes).map(([k,r])=>[k,r.hint]))};

const legendRelations=Object.fromEntries(Object.entries(kind).map(([type,style])=>[type,style.description||style.v]));
const legendCounts={topic:topics.size,methodGroup:methodGroups.size,...Object.fromEntries(activeResourceKinds.map(k=>[k,D.resources.filter(r=>r.kind===k).length])),...Object.fromEntries([...periodKeys,...tierKeys].map(k=>[k,0])),approach:groups.size};
for(const p of D.papers){
 legendCounts[publicationYearKey(p.year)]++;
 legendCounts[tierKeyOf(p.id)]++;
}

const legendFamilies=[
 {id:'method',label:'Methodik',node:['topic','methodGroup','approach'],rel:groups.size?['task','belongs']:[]},
 {id:'literature',label:'Literatur',paperMode:'year',node:periodKeys,rel:['extends','compares','cites']},
 {id:'literatureTier',label:'Literaturstufe',paperMode:'tier',node:tierKeys,rel:[]},
 {id:'resource',label:'Ressourcen',node:activeResourceKinds,rel:activeResourceKinds.length?['resourceDoc','resourceLink']:[]}
];
const legendShortNames={topic:'Leitfragen',methodGroup:'Methodengruppen',approach:'Bausteine'};

function legendSymbol(dimension,key){
 if(dimension==='rel')return artwork(key);
 if(resourceTypes[key])return resourceIcon(key);
 if(tierStatus[key]){
  const tier=tierStatus[key];
  return '<svg class="resourceIcon tierIcon" aria-hidden="true" width="17" height="17" viewBox="0 0 20 20"><circle cx="10" cy="10" r="8.7" fill="'+tier.fill+'" stroke="'+tier.stroke+'" stroke-width="1.4"/>'+nodeCategoryMark(key,10,10,8.7)+'</svg>';
 }
 if(periodStatus[key]){const p=periodStatus[key];return '<i aria-hidden="true" class="symbol yearSymbol" style="background:'+p.fill+';border-color:'+p.stroke+'"></i>'}
 if(key==='methodGroup')return '<svg class="guideLegendIcon" aria-hidden="true" width="14" height="13" viewBox="0 0 16 16"><rect x="1" y="3" width="14" height="10" rx="3" fill="var(--graph-method-fill)" stroke="var(--graph-method-line)" stroke-width="1.5"/></svg>';
 if(key==='topic')return '<svg class="guideLegendIcon" aria-hidden="true" width="14" height="13" viewBox="0 0 16 16"><path d="M1 8L4.5 2H11.5L15 8 11.5 14H4.5Z" fill="var(--graph-topic-fill)" stroke="var(--graph-topic-line)" stroke-width="1.5"/>'+nodeCategoryMark('topic',8,8,6.3)+'</svg>';
 return '<i aria-hidden="true" class="symbol '+(key==='approach'?'diamond':key)+'"></i>';
}
function legendHelpContent(dimension){
 const [first,second]=tierDefinitions,named=t=>esc(t.code+' · '+t.label);
 const tierRings=first?named(first)+' hat einen durchgezogenen violetten Rand'+(second?', '+named(second)+' einen gestrichelten korallfarbenen Rand':'')+'. ':'';
 const tierHelp=first?'«Literaturstufe» färbt die Kreise nach der Einordnung der Arbeit. Beim Hineinzoomen steht das Kürzel im Kreis: '+tierDefinitions.map(t=>esc(t.code)).join(', ')+'. In der Architektur steht dieses Kürzel auch bei der Jahresfärbung im Kreis. Ein Klick auf die Zeilenbezeichnung wechselt die Einfärbung, ein Klick auf einen Eintrag der inaktiven Zeile zeigt direkt diese Auswahl. ':'';
 if(dimension==='node')return '<p><b>Leitfragen</b> sind gelbe Sechsecke. Beim Hineinzoomen erscheint darin ein Fragezeichen. <b>Methodengruppen</b> bündeln mögliche Lösungswege. <b>Bausteine</b> beschreiben einzelne Verfahren oder Entwurfsentscheidungen. Software trägt ein türkisfarbenes Achteck mit Codeklammern. Die Farben der Themenflächen, der Themenfilter und der kleinen Kartenübersicht bezeichnen dieselben Themen.</p>'+
  '<p><b>Arbeiten</b> erscheinen als Kreise. «Jahr» verwendet Grüntöne. Je dunkler die grüne Füllung, desto neuer die Publikation. '+tierRings+tierHelp+'Ein bereits online erschienener Artikel kann ein späteres Heftjahr haben. Der goldene Ring markiert die Auswahl. Benchmarks, Datensätze, Software und Industrielösungen haben eigene Symbole.</p>';
 const glossary=legendFamilies.flatMap(f=>f.rel).filter(k=>kind[k]).map(k=>'<div><dt>'+familyMark(k)+'</dt><dd>'+esc(kind[k].description||legendRelations[k])+'</dd></div>').join('');
 return '<p>Lies jeden Pfeil vom Startknoten über das Verb zum Zielknoten. «Ausgehend» beginnt bei deiner Auswahl, «eingehend» endet dort. Halte den Mauszeiger über eine Linie, um beide Endpunkte zu sehen. Im Detail findest du die Aussage und den Beleg.</p><dl>'+glossary+'</dl>';
}
function setLegendHelp(dimension,on){
 const section=document.getElementById(dimension+'LegendGuide'),button=document.getElementById(dimension+'LegendHelp');
 button.setAttribute('aria-expanded',String(on));section.hidden=!on;
 $('#legendExplanations').hidden=[...$('#legendExplanations').children].every(s=>s.hidden);
}
function initLegendHelp(){
 for(const dimension of ['node','rel']){
  const container=document.getElementById(dimension+'LegendGuide');
  container.innerHTML=legendHelpContent(dimension)+'<p class="familyHint">Klicke auf eine Gruppenüberschrift wie «Ressourcen», um alle zugehörigen Typen aus- oder einzublenden. Ein waagrechter Strich im Kästchen steht für eine teilweise eingeblendete Gruppe.</p>';
 }
}

// Hover and keyboard focus are a lens over the active filters. Commitments made
// by clicking the legend live exclusively in S.types and S.nodeKinds.
let legendPeek=null,legendPreviewTimer=0,legendPointerOn=null,legendFocusOn=null;
let legendMuted=null,legendKeyboard=true,legendPreviewMarks=[];
function legendKindOf(id){
 return papers[id]?paperStatus(id):topics.has(id)?'topic':methodGroups.has(id)?'methodGroup':'approach';
}
function peekExtra(peek){
 if(!peek)return false;
 return !(peek.dim==='node'?S.nodeKinds:S.types).has(peek.key);
}
let compactBeforePeek=null;
function preserveCompactForPeek(){
 if(!S.localMode||!S.localCompact||!localPositions||compactBeforePeek)return;
 const anchor=S.sel||S.localAnchor;
 compactBeforePeek={anchor,depth:localDepth,cluster:clusterScope,positions:localPositions,
                    key:localPositionKey,paths:localPaths,point:{...localPositions.get(anchor)}};
}
function restoreCompactAfterPeek(){
 const saved=compactBeforePeek;if(!saved)return;
 compactBeforePeek=null;
 if(!S.localMode||!S.localCompact||(S.sel||S.localAnchor)!==saved.anchor||
    localDepth!==saved.depth||clusterScope!==saved.cluster)return;
 // Reuse the exact coordinate map, including any node the reader has dragged.
 localPositions=saved.positions;localPositionKey=saved.key;localPaths=saved.paths;
 coordinates=saved.positions;
}
function pinPreviewAnchor(){
 const saved=compactBeforePeek;if(!saved||localPositions===saved.positions)return;
 const at=localPositions.get(saved.anchor);if(!at)return;
 const dx=saved.point.x-at.x,dy=saved.point.y-at.y;
 if(!dx&&!dy)return;
 const translate=p=>{p.x+=dx;p.y+=dy};
 const meta=neighborEllipseMaps.get(localPositions);
 for(const p of localPositions.values())translate(p);
 for(const p of meta.initial.values())translate(p);
 for(const l of meta.boxes.values())translate(l.box);
 for(const region of meta.regions.values())translate(region);
 scene.nodes=scene.ids.map(node);
}
function makeScene(){
 const peek=legendPeek;
 if(!peekExtra(peek)){restoreCompactAfterPeek();makeFilteredScene();return}
 const nodeKinds=S.nodeKinds,types=S.types;
 preserveCompactForPeek();
 try{
  if(peek.dim==='node')S.nodeKinds=new Set([...nodeKinds,peek.key]);
  else S.types=new Set([...types,peek.key]);
  makeFilteredScene();pinPreviewAnchor();
 }finally{S.nodeKinds=nodeKinds;S.types=types}
}
function clearLegendEmphasis(){
 for(const el of legendPreviewMarks){
  el.classList.remove('legendHit');
  if(el.classList.contains('netedge'))for(const p of ['stroke','stroke-dasharray','marker-end','stroke-width'])el.style.removeProperty(p);
 }
 legendPreviewMarks=[];svg.removeAttribute('data-legend-preview');
}
function showLegendEmphasis(){
 clearLegendEmphasis();
 const peek=legendPeek;if(!peek)return;
 svg.setAttribute('data-legend-preview',peek.dim+':'+peek.key);
 const isNode=peek.dim==='node',hits=new Set();let edgeCount=0;
 if(isNode){
  for(const id of scene.ids)if(legendKindOf(id)===peek.key)hits.add(id);
 }else for(const e of scene.edges){
  const pair=e.pair||literaturePairs.get(pairKey(e.a,e.b));
  const roles=pair?(typeof paperPairEvidence==='function'?paperPairEvidence(pair):[pair.base,...pair.transfers].filter(Boolean)):[e];
  if(!roles.some(r=>r.t===peek.key))continue;
  const el=pathEls.get(e.id);if(!el)continue;
  const style=kind[peek.key];el.classList.add('legendHit');legendPreviewMarks.push(el);
  el.style.setProperty('stroke',style.c);el.style.setProperty('stroke-dasharray',style.d||'none');
  el.style.setProperty('marker-end',directional(peek.key)?'url(#tip-'+peek.key+')':'none');
  el.style.setProperty('stroke-width',String(Math.max(2.35,1.6/physicalScale())));
  hits.add(e.a);hits.add(e.b);edgeCount++;
 }
 for(const id of hits){const el=nodeEls.get(id);if(el){el.classList.add('legendHit');legendPreviewMarks.push(el)}}
 const title=isNode?(legendNodeText[peek.key]||peek.key):kind[peek.key].v;
 const unit=isNode?hits.size+' Knoten':edgeCount+' '+(edgeCount===1?'Verbindung':'Verbindungen')+' · '+hits.size+' Knoten';
 const hidden=peekExtra(peek);
 const note=hidden&&hits.size?' · Temporär eingeblendet':'';
 $('#readout').textContent='Vorschau · '+title+' · '+unit+note;
}
function setLegendPeek(button){
 clearTimeout(legendPreviewTimer);legendPreviewTimer=0;
 if(button===legendMuted||$('#panel').classList.contains('archActive'))button=null;
 if(button&&paperModeOf(button.dataset.legendNode)&&paperModeOf(button.dataset.legendNode)!==S.paperColorMode)button=null;
 const next=button?{dim:button.hasAttribute('data-legend-node')?'node':'rel',key:button.dataset.legendNode||button.dataset.legendRel}:null;
 if(legendPeek?.dim===next?.dim&&legendPeek?.key===next?.key)return;
 const needsPaint=peekExtra(legendPeek)||peekExtra(next);
 legendPeek=next;
 if(needsPaint){paintNetwork()}else{highlight()}
}
function queueLegendPeek(button){
 clearTimeout(legendPreviewTimer);legendPreviewTimer=0;
 if(!button||button===legendMuted){setLegendPeek(null);return}
 const dim=button.hasAttribute('data-legend-node')?'node':'rel',key=button.dataset.legendNode||button.dataset.legendRel;
 if(peekExtra({dim,key})){
  // Avoid repeatedly routing the full diagram when the pointer sweeps across hidden types.
  legendPreviewTimer=setTimeout(()=>{setLegendPeek(button)},95);
 }else setLegendPeek(button);
}
function activeLegendButton(){
 return legendPointerOn||legendFocusOn;
}
function initLegendPreview(){
 const keys=$('#mapKeys');
 const buttonFor=element=>$('#panel').classList.contains('archActive')?null:element?.closest?.('[data-legend-node],[data-legend-rel]')||null;
 const isInside=el=>el&&keys.contains(el);
 keys.addEventListener('pointerover',e=>{
  if(e.pointerType==='touch')return;
  const b=buttonFor(e.target);if(!b||legendPointerOn===b)return;
  legendPointerOn=b;legendMuted=null;queueLegendPeek(activeLegendButton());
 });
 keys.addEventListener('pointerout',e=>{
  if(e.pointerType==='touch')return;
  const from=buttonFor(e.target),next=buttonFor(e.relatedTarget);
  if(!from||from===next)return;
  if(legendMuted===from)legendMuted=null;
  legendPointerOn=isInside(next)?next:null;queueLegendPeek(activeLegendButton());
 });
 document.addEventListener('pointerdown',e=>{
  legendKeyboard=false;legendFocusOn=null;
  const b=buttonFor(e.target);legendMuted=isInside(b)?b:null;setLegendPeek(null);
 },true);
 document.addEventListener('keydown',e=>{
  if(e.key==='Tab'||e.key.startsWith('Arrow')){legendKeyboard=true;legendPointerOn=null;legendMuted=null}
  if(e.key==='Escape'&&keys.contains(document.activeElement)){
   const active=Boolean(legendPeek||legendPreviewTimer);legendMuted=buttonFor(document.activeElement);setLegendPeek(null);
   if(active){e.preventDefault();e.stopImmediatePropagation()}
  }
 },true);
 keys.addEventListener('focusin',e=>{
  const button=buttonFor(e.target);
  if(!legendKeyboard||!button)return;
  legendFocusOn=button;legendMuted=null;queueLegendPeek(activeLegendButton());
 });
 keys.addEventListener('focusout',e=>{
  if(legendMuted===buttonFor(e.target))legendMuted=null;
  legendFocusOn=null;queueLegendPeek(activeLegendButton());
 });
 window.addEventListener('blur',()=>{legendPointerOn=legendFocusOn=legendMuted=null;setLegendPeek(null)});
}

function legendMarkup(dimension){
 const isNode=dimension==='node',title=isNode?'Knoten':'Verbindungen';
 const rows=legendFamilies.map(family=>{
  const keys=family[dimension].filter(k=>isNode?legendNodeKinds.includes(k):Boolean(kind[k]));
  if(!keys.length)return '';
  const name=isNode&&family.id==='literature'?'Jahr':family.label;
  const options=keys.map(k=>{
   const label=isNode?(legendShortNames[k]||legendNodeText[k]):kind[k].v;
   const description=isNode?legendNodeDescription[k]:kind[k].description||legendRelations[k]||'';
   const count=isNode?' ('+legendCounts[k]+')':'';
   const tier=tierStatus[k];
   return '<button class="legendToggle" type="button" data-legend-'+dimension+'="'+esc(k)+'" aria-label="'+esc(label+count)+'" aria-pressed="true" title="'+esc(description+count+' · Zeigen für Vorschau, Umschalt-Klick für Einzelauswahl.')+'">'+legendSymbol(dimension,k)+'<span>'+esc(tier?tier.label:label)+'</span></button>'; // a tier's code stands in its circle
  }).join('');
  return '<div role="group" aria-label="'+esc(name)+'" data-legend-family="'+family.id+'"><button type="button" aria-pressed="true" class="legendFamilyToggle" data-legend-group="'+family.id+'"><i aria-hidden="true"></i>'+esc(name)+'</button><div class="legendOptions">'+options+'</div></div>';
 }).join('');
 const help=isNode?'Knoten und Farben lesen':'Verbindungen lesen';
 const commands='<span class="legendActions"><button type="button" data-legend-all="'+dimension+'" aria-label="Alle '+title+'typen einblenden">Alle</button><button type="button" data-legend-none="'+dimension+'" aria-label="Alle '+title+'typen ausblenden">Keine</button></span>';
 const rings=tierDefinitions.slice(0,2).map(t=>'<span title="'+esc(t.label)+'"><i class="tierRing'+t.index+'"></i>'+esc(t.code)+'</span>').join('');
 const note=(name,cls,content)=>'<div class="legendNote '+cls+'"><strong>'+name+'</strong><div>'+content+'</div></div>';
 const notes=(rings&&activePeriods.length?note('Jahresrand','yearTierNote',rings):'')+(D.papers.some(p=>lacksPdf(p.id))?note('Ohne PDF','noPdfNote','<span><i></i>blasse Füllung</span>'):'');
 return '<div class="legendHead"><strong>'+title+'</strong>'+commands+'<span class="legendActiveCount" data-legend-count aria-label="Aktive Typen"></span>'+(isNode||!ARCH?'':'<span id="archEdgeCount" aria-live="polite"></span>')+'</div>'+rows+(isNode?notes+checkMarkup()+(ARCH?architectureRoleMarkup():''):'')+
  '<button class="legendHelpButton" type="button" data-legend-help="'+dimension+'" id="'+dimension+'LegendHelp" aria-expanded="false" aria-controls="'+dimension+'LegendGuide">'+help+'</button>';
}
function legendScope(isNode){
 const arch=$('#panel').classList.contains('archActive');
 const keys=isNode?(arch?paperModeKeys[S.paperColorMode]:currentLegendNodeKinds()):(arch?archRelations:legendFamilies.flatMap(f=>f.rel));
 return {arch,keys,active:isNode?S.nodeKinds:arch?archEdgeSelection:S.types};
}
function batchLegend(keys,active,show){
 for(const key of keys){if(show)active.add(key);else active.delete(key)}
}
function checkMarkup(){
 const counts=checkCounts();
 return '<div class="checkFilter" role="group" aria-label="'+esc(U.check.title)+'" data-check-filter><strong>'+esc(U.check.title)+'</strong><div class="legendOptions">'+
  checkStates.map(k=>'<button type="button" class="checkToggle" data-check="'+k+'" aria-pressed="'+(S.check===k)+'"'+(k==='all'?'':' title="'+esc(U.check.hint[k])+'"')+'><span>'+esc(U.check[k])+'</span>'+(k==='all'?'':' <small>'+counts[k]+'</small>')+'</button>').join('')+'</div></div>';
}
function legendOnly(){
 for(const [element,dimension] of [[$('#nodeLegend'),'node'],[$('#lineLegend'),'rel']]){
  const isNode=dimension==='node';
  const {arch,keys,active}=legendScope(isNode);
  if(!element.hasAttribute('data-built')){
   element.innerHTML=legendMarkup(dimension);
   element.setAttribute('data-built','1');element.setAttribute('role','group');
  }
  const roleKeys=arch&&isNode?Object.keys(archRoleNames):[];
  const selected=keys.filter(k=>active.has(k)).length+roleKeys.filter(k=>archPaperRoles.has(k)).length;
  const total=keys.length+roleKeys.length;
  const count=element.querySelector('[data-legend-count]');
  count.textContent=selected+'/'+total;
  count.setAttribute('aria-label',selected+' von '+total+' Typen aktiv');
  element.querySelector('[data-legend-all]').disabled=selected===total;
  element.querySelector('[data-legend-none]').disabled=selected===0;
  for(const button of element.querySelectorAll('.legendToggle')){
   const role=button.dataset.archRole;
   const key=isNode?button.dataset.legendNode:button.dataset.legendRel;
   button.setAttribute('aria-pressed',String(role?archPaperRoles.has(role):active.has(key)));
   if(!isNode&&archRelations.includes(key)){
    button.querySelector('span').textContent=arch?archTypes[key]:kind[key].v;
    button.setAttribute('aria-label',arch?archTypes[key]:kind[key].v);
   }
  }
  for(const button of element.querySelectorAll('[data-check]'))button.setAttribute('aria-pressed',String(S.check===button.dataset.check));
  for(const button of element.querySelectorAll('.legendFamilyToggle')){
   const family=legendFamilies.find(f=>f.id===button.dataset.legendGroup);
   const types=family[dimension].filter(k=>keys.includes(k)),shown=types.filter(k=>active.has(k)).length;
   const state=shown===0?'false':shown===types.length?'true':'mixed';
   button.setAttribute('aria-pressed',state);
   const label=button.textContent+' · '+(isNode?'Knotentypen':'Verbindungstypen');
   button.setAttribute('aria-label',label);
   button.title=label+' · '+shown+' von '+types.length+' aktiv · Gruppe '+(shown?'ausblenden':'einblenden');
   if(isNode&&family.paperMode){
    const current=family.paperMode===S.paperColorMode;
    button.parentElement.dataset.activePaperMode=String(current);
    button.setAttribute('aria-current',String(current));
    const name=button.textContent;
    button.setAttribute('aria-label',name+(current?' · aktuelle Einfärbung':' · Einfärbung aktivieren'));
    button.title=current?name+' · aktuelle Einfärbung · '+shown+' von '+family.node.length+' Gruppen aktiv':name+' · Einfärbung und zugehörige Filter aktivieren';
   }
  }
 }
 syncGuideMenus();
}

function revealLegendItem(id){
 const resolved=ideas[id]?byItem.get(id)[0]:id;
 const required=papers[resolved]||groups.has(resolved)||topics.has(resolved)||methodGroups.has(resolved)?legendKindOf(resolved):null;
 if(!required||S.nodeKinds.has(required))return;
 S.nodeKinds.add(required);
 makeScene();
 legendOnly();
}

function endpointsForLegend(type){
 if(type==='task')return [...activeMethodPaths().edges].map(e=>[e.a,e.b]);
 const records=type==='belongs'?[...membership,...componentEdges]:
    type.startsWith('resource')?resourceEdges:[...literaturePairs.values()].flatMap(paperPairEvidence);
 return records.filter(e=>e&&e.t===type&&(!papers[e.a]||tagMatches(e.a))&&(!papers[e.b]||tagMatches(e.b))).map(e=>[e.a,e.b]);
}
// If two incompatible legend selections would suppress an entire relation,
// expose its actual endpoint types. Method filters keep their existing scope.
function ensureRelationEndpoints(type){
 const nodeKind=legendKindOf;
 const pairs=endpointsForLegend(type);
 if(!pairs.length||pairs.some(([a,b])=>S.nodeKinds.has(nodeKind(a))&&S.nodeKinds.has(nodeKind(b))))return;
 for(const [a,b] of pairs){S.nodeKinds.add(nodeKind(a));S.nodeKinds.add(nodeKind(b))}
}
function changeLegend(event){
 const btn=event.target.closest('button');if(!btn)return;
 legendMuted=(legendPointerOn===btn||legendFocusOn===btn)?btn:null;setLegendPeek(null);
 const dimension=event.currentTarget.id==='nodeLegend'?'node':'rel',isNode=dimension==='node';
 const {arch,active,keys}=legendScope(isNode);
 if(btn.hasAttribute('data-legend-help')){
  setLegendHelp(dimension,btn.getAttribute('aria-expanded')!=='true');return;
 }
 if(btn.dataset.check){S.check=btn.dataset.check;legendOnly();highlight();updateDetail();return}
 const role=btn.dataset.archRole;
 const targetFamily=legendFamilies.find(f=>f.id===btn.dataset.legendGroup);
 const nextMode=isNode&&(targetFamily?.paperMode||paperModeOf(btn.dataset.legendNode));
 if(btn.hasAttribute('data-legend-all')||btn.hasAttribute('data-legend-none')){
  const show=btn.hasAttribute('data-legend-all');
  batchLegend(keys,active,show);
  if(arch&&isNode)batchLegend(Object.keys(archRoleNames),archPaperRoles,show);
 }else if(role&&arch){
  const show=!archPaperRoles.has(role)||event.shiftKey;
  if(event.shiftKey)archPaperRoles.clear();
  if(show){archPaperRoles.add(role);if(!keys.some(k=>active.has(k)))batchLegend(keys,active,true)}
  else archPaperRoles.delete(role);
 }else if(nextMode&&nextMode!==S.paperColorMode){
  switchPaperMode(nextMode,btn.dataset.legendNode,!!btn.dataset.legendNode&&event.shiftKey);
 }else if(targetFamily){
  const types=targetFamily[dimension].filter(key=>keys.includes(key));
  batchLegend(types,active,!types.some(key=>active.has(key)));
 }else if(btn.classList.contains('legendToggle')){
  const key=isNode?btn.dataset.legendNode:btn.dataset.legendRel;
  if(!keys.includes(key))return;
  if(event.shiftKey){
   batchLegend(keys,active,false);active.add(key);
   if(!arch&&!isNode)ensureRelationEndpoints(key);
  }else if(active.has(key))active.delete(key);else active.add(key);
 }else return;
 if(arch){
  if(isNode&&!role&&!btn.hasAttribute('data-legend-none')&&!archPaperRoles.size&&paperModeKeys[S.paperColorMode].some(k=>active.has(k)))batchLegend(Object.keys(archRoleNames),archPaperRoles,true);
  if(isNode)retainedArchPaper=null;
  legendOnly();renderArchitecture();return;
 }
 makeScene();
 if(S.sel&&!scene.idSet.has(S.sel)){
  clearSelection();setHash(null,'');
 }else{
  S.hover=S.hoverEdge=null;
  if(S.edge&&!scene.edges.some(edge=>edge.id===S.edge))S.edge=null;
 }
 paintNetwork();updateDetail();
}

$('#lineLegend').addEventListener('click',changeLegend);
$('#nodeLegend').addEventListener('click',changeLegend);

// A map overview shows the viewing window on the complete network.
const miniMap=document.getElementById('mapNavigator'),miniCanvas=miniMap.querySelector('canvas');
let miniKey='',miniTransform=null,miniActivePointer=null;
let miniBackground=document.createElement('canvas');

const miniColors = new Map();
function miniColor(paint) {
 if(!miniColors.has(paint)){
  const cssName=paint.slice(4,-1);
  miniColors.set(paint,getComputedStyle(document.documentElement).getPropertyValue(cssName).trim());
 }
 return miniColors.get(paint);
}
window.addEventListener('graph-theme-change',()=>{
 miniColors.clear();
 miniKey='';
 updateMiniMap();
});
function updateMiniMap(){
 const hide=Boolean(S.topic);miniMap.hidden=hide;
 if(hide||!S.fit||!S.cam||!scene.nodes.length||!miniCanvas.clientWidth)return;
 const box=miniCanvas.getBoundingClientRect(),w=Math.round(box.width),h=Math.round(box.height);
 if(!w||!h)return;
 const pixelRatio=Math.min(2,window.devicePixelRatio||1);
 const key=[document.documentElement.dataset.theme,w,h,pixelRatio,scene.edges.length,scene.edges.map(e=>e.id).join(','),scene.nodes.map(n=>n.id+':'+Math.round(n.x)+':'+Math.round(n.y)).join(',')].join('|');
 if(key!==miniKey){
  miniKey=key;
  const x0=Math.min(...scene.nodes.map(n=>n.x))-130,y0=Math.min(...scene.nodes.map(n=>n.y))-100;
  const maxX=Math.max(...scene.nodes.map(n=>n.x))+130,maxY=Math.max(...scene.nodes.map(n=>n.y))+100;
  const k=Math.min(w/(maxX-x0),h/(maxY-y0)),dx=(w-(maxX-x0)*k)/2-x0*k,dy=(h-(maxY-y0)*k)/2-y0*k;
  miniTransform={k,dx,dy,w,h};
  miniBackground.width=miniCanvas.width=Math.round(w*pixelRatio);
  miniBackground.height=miniCanvas.height=Math.round(h*pixelRatio);
  const ctx=miniBackground.getContext('2d');ctx.scale(pixelRatio,pixelRatio);
  ctx.fillStyle=miniColor('var(--graph-mini-bg)');ctx.fillRect(0,0,w,h);ctx.strokeStyle=miniColor('var(--graph-mini-edge)');ctx.globalAlpha=.54;ctx.lineWidth=.45;ctx.beginPath();
  for(const edge of scene.edges){
   const a=coordinates.get(edge.a),b=coordinates.get(edge.b);
   ctx.moveTo(a.x*k+dx,a.y*k+dy);ctx.lineTo(b.x*k+dx,b.y*k+dy);
  }
  ctx.stroke();ctx.globalAlpha=1;
  for(const n of scene.nodes){ctx.fillStyle=miniColor(clusterInfo(n.id).color);ctx.fillRect(n.x*k+dx-.6,n.y*k+dy-.6,1.2,1.2)}
 }
 const {k,dx,dy}=miniTransform,view=svg.viewBox.baseVal,ctx=miniCanvas.getContext('2d');
 ctx.setTransform(1,0,0,1,0,0);ctx.drawImage(miniBackground,0,0);ctx.setTransform(pixelRatio,0,0,pixelRatio,0,0);
 const x=Math.max(.8,view.x*k+dx),y=Math.max(.8,view.y*k+dy);
 const right=Math.min(w-.8,(view.x+view.width)*k+dx),bottom=Math.min(h-.8,(view.y+view.height)*k+dy);
 if(right>x&&bottom>y){ctx.fillStyle=miniColor('var(--graph-mini-window)');ctx.strokeStyle=miniColor('var(--graph-mini-outline)');ctx.lineWidth=1.4;ctx.fillRect(x,y,right-x,bottom-y);ctx.strokeRect(x,y,right-x,bottom-y)}
}
function navigateMini(event){
 if(!miniTransform||!S.cam)return;
 const r=miniCanvas.getBoundingClientRect(),m=miniTransform;
 const x=(event.clientX-r.left-m.dx)/m.k,y=(event.clientY-r.top-m.dy)/m.k;
 const newZoom=S.zoom<=1.02?nativeZoom()*.80:S.zoom;
 cameraTo(newZoom,x,y);lastReadingCenter={x,y};
}
miniMap.addEventListener('pointerdown',e=>{if(e.button!==0)return;miniActivePointer=e.pointerId;try{miniMap.setPointerCapture(e.pointerId)}catch(_){}navigateMini(e);e.preventDefault()});
miniMap.addEventListener('pointermove',e=>{if(miniActivePointer===e.pointerId)navigateMini(e)});
miniMap.addEventListener('pointerup',()=>{miniActivePointer=null});
miniMap.addEventListener('pointercancel',()=>{miniActivePointer=null});
miniMap.addEventListener('keydown',e=>{
 if(e.key==='Enter'||e.key===' '){e.preventDefault();fitAll();paintNetwork();return}
 const delta={ArrowLeft:[-.6,0],ArrowRight:[.6,0],ArrowUp:[0,-.6],ArrowDown:[0,.6]}[e.key];
 if(delta&&S.cam){e.preventDefault();const v=svg.viewBox.baseVal;cameraTo(S.zoom,S.cam.x+delta[0]*v.width,S.cam.y+delta[1]*v.height)}
});

const mapBar=document.getElementById('mapScroll'),mapBarInner=document.getElementById('mapScrollWidth');
let scrollOffsetForCamera=0;
function syncMapScroll(){
 if(!mapBar||!S.fit||!S.cam)return;
 const scale=physicalScale(),width=mapBar.clientWidth,view=width/scale;
 // The visible nodes may extend beyond the last explicit fit after clearing a filter.
 let left=Math.min(S.fit.x-S.fit.w/2,S.cam.x-view/2),right=Math.max(S.fit.x+S.fit.w/2,S.cam.x+view/2);
 for(const n of scene.nodes){
  const label=scene.labelMap&&scene.labelMap.get(n.id),box=label&&label.box;
  left=Math.min(left,n.x-nodeR(n.id)-16,box?box.x-16:Infinity);
  right=Math.max(right,n.x+nodeR(n.id)+16,box?box.x+box.w+16:-Infinity);
 }
 mapBarInner.style.width=Math.max(width,Math.round((right-left)*scale))+'px';
 const target=Math.round((S.cam.x-view/2-left)*scale);mapBar.scrollLeft=target;
 scrollOffsetForCamera=mapBar.scrollLeft;mapBar.dataset.left=String(left);updateMiniMap();
}
mapBar.addEventListener('scroll',()=>{
 const offset=mapBar.scrollLeft;
 if(Math.abs(offset-scrollOffsetForCamera)<1||!S.cam)return;
 scrollOffsetForCamera=offset;
 const x=Number(mapBar.dataset.left)+(offset+mapBar.clientWidth/2)/physicalScale();
 S.cam={x,y:S.cam.y};applyCamera();
});
let footerWidth=-1,footerSpace=0;
function sizeMapWindow(){
 const panel=$('#panel');
 const immersive=panel.classList.contains('immersive');
 const arch=panel.classList.contains('archActive');
 if(arch)measureFixedArchHeader();
 if(!arch||footerWidth!==(immersive?-panel.clientWidth:panel.clientWidth)){ // the architecture keeps the map's footer space
  if(arch)panel.classList.remove('archActive');
  footerSpace=document.querySelector('.legendbar').getBoundingClientRect().height+mapBar.offsetHeight+(immersive?0:48);
  footerWidth=immersive?-panel.clientWidth:panel.clientWidth;
  if(arch)panel.classList.add('archActive');
 }
 const y=visual.getBoundingClientRect().top+(immersive?0:window.scrollY),below=footerSpace;
 const readingHeight=arch&&!immersive?stageArchReadingHeight():0;
 // full screen also keeps the panel's bottom border inside the window; flooring keeps a fraction from adding a scrollbar
 const h=Math.floor(Math.max(readingHeight,window.innerWidth<=650?170:190,window.innerHeight-y-below-(immersive?panel.clientTop:0)));
 const height=h+'px';
 if(visual.style.getPropertyValue('--map-window')!==height)visual.style.setProperty('--map-window',height);
}

const guidePicker=(()=>{
 const source=$('#topicSelect'),trigger=$('#guideTrigger'),value=$('#guideValue'),list=$('#guideChoices');
 let items=[],active=-1,committed=-1,phrase='',typedAt=0;

 function place(){
  if(list.hidden)return;
  const frame=trigger.getBoundingClientRect(),view=window.visualViewport;
  const panel=$('#panel'),panelLeft=panel.getBoundingClientRect().left+panel.clientLeft;
  const viewportLeft=view?.offsetLeft||0,top=(view?.offsetTop||0)+6;
  const viewportWidth=Math.min(document.documentElement.clientWidth,view?.width||innerWidth);
  const left=Math.max(viewportLeft+6,panelLeft),right=Math.min(viewportLeft+viewportWidth-6,document.documentElement.getBoundingClientRect().right,panelLeft+panel.clientWidth);
  const width=Math.max(1,right-left);
  const bottom=top+Math.max(1,(view?.height||innerHeight)-12),gap=3;
  const below=bottom-frame.bottom-gap,above=frame.top-top-gap;
  list.style.setProperty('--guide-max-width',width+'px');
  list.style.setProperty('--guide-max-height',Math.max(1,below,above)+'px');
  const popup=list.getBoundingClientRect();
  const x=Math.max(left,Math.min(frame.left,left+width-popup.width));
  const y=below>=popup.height-.5||below>=above?frame.bottom+gap:frame.top-gap-popup.height;
  list.style.left=x+'px';list.style.top=Math.max(top,Math.min(y,bottom-popup.height))+'px';
 }
 function mark(index,scroll=true){
  if(active>=0)items[active].removeAttribute('data-active');
  active=Math.max(0,Math.min(index,items.length-1));
  const item=items[active];if(!item)return;
  item.setAttribute('data-active','');trigger.setAttribute('aria-activedescendant',item.id);
  if(scroll){
   const top=item.offsetTop,bottom=top+item.offsetHeight;
   if(top<list.scrollTop)list.scrollTop=top;
   else if(bottom>list.scrollTop+list.clientHeight)list.scrollTop=bottom-list.clientHeight;
  }
 }
 function open(){
  if(!list.hidden||!items.length)return;
  list.hidden=false;
  if(typeof list.showPopover==='function')list.showPopover();
  trigger.setAttribute('aria-expanded','true');place();mark(committed);
 }
 function close(){
  if(list.hidden)return;
  if(typeof list.hidePopover==='function')list.hidePopover();
  list.hidden=true;trigger.setAttribute('aria-expanded','false');trigger.removeAttribute('aria-activedescendant');
  if(active>=0)items[active].removeAttribute('data-active');active=-1;phrase='';
 }
 function sync(){
  if(!items.length)return;
  const index=source.selectedIndex;
  if(index<0)return;
  const reset=source.options[0].text;
  if(items[0].firstChild.textContent!==reset)items[0].firstChild.textContent=reset;
  if(committed>=0&&committed!==index)items[committed].setAttribute('aria-selected','false');
  items[index].setAttribute('aria-selected','true');
  const label=source.options[index].text;
  if(value.textContent!==label)value.textContent=label;
  trigger.title=source.title;
  if(!list.hidden&&committed!==index)mark(index);
  committed=index;
 }
 function build(){
  items=Array.from(source.options,(option,index)=>{
   const el=document.createElement('div'),label=document.createElement('span');
   el.id='guideOption-'+(option.value||'empty');el.dataset.guideValue=option.value;el.setAttribute('role','option');
   el.setAttribute('aria-selected','false');label.textContent=option.text;el.append(label);
   const about=option.value&&questionText(topics.get(option.value));
   if(about){const small=document.createElement('small');small.textContent=about;el.append(small)}
   return el;
  });
  list.replaceChildren(...items);committed=-1;active=-1;sync();
 }
 function choose(index){
  if(index<0)return;
  close();
  if(index!==source.selectedIndex){
   source.selectedIndex=index;source.dispatchEvent(new Event('change',{bubbles:true}));
  }
 }
 function typeahead(char){
  const now=performance.now(),letter=char.toLocaleLowerCase('de');
  phrase=now-typedAt<850?phrase+letter:letter;typedAt=now;
  const repeated=[...phrase].every(c=>c===letter),prefix=repeated?letter:phrase;
  const current=list.hidden?committed:active,first=current+(repeated?1:0);
  for(let i=0;i<items.length;i++){
   const index=(first+i+items.length)%items.length;
   if(source.options[index].text.toLocaleLowerCase('de').startsWith(prefix)){
    if(list.hidden)choose(index);else mark(index);return;
   }
  }
 }
 trigger.addEventListener('click',()=>{if(list.hidden){phrase='';open()}else close()});
 trigger.addEventListener('keydown',e=>{
  const shown=!list.hidden;
  if(e.key==='Tab'){if(shown)choose(active);return}
  if(e.key==='Escape'){
   if(shown){e.preventDefault();e.stopPropagation();close()}return;
  }
  if(e.ctrlKey||e.metaKey)return;
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){
   e.preventDefault();e.stopPropagation();phrase='';
   if(e.altKey&&shown&&e.key==='ArrowUp'){choose(active);return}
   open();if(!e.altKey)mark(active+(e.key==='ArrowDown'?1:-1));return;
  }
  if(e.altKey)return;
  if(e.key==='Home'||e.key==='End'){e.preventDefault();phrase='';open();mark(e.key==='Home'?0:items.length-1);return}
  if(e.key==='Enter'||(e.key===' '&&(!phrase||performance.now()-typedAt>=850))){
   e.preventDefault();e.stopPropagation();if(shown)choose(active);else{phrase='';open()}return;
  }
  if(e.key.length===1&&!e.isComposing){e.preventDefault();typeahead(e.key);}
 });
 list.addEventListener('pointerdown',e=>{if(e.pointerType==='mouse')e.preventDefault()});
 list.addEventListener('pointermove',e=>{
  const el=e.target.closest('[role=option]');
  if(el&&e.pointerType==='mouse'&&el!==items[active])mark(items.indexOf(el),false);
 });
 list.addEventListener('click',e=>{
  const el=e.target.closest('[role=option]');if(!el)return;
  trigger.focus({preventScroll:true});choose(items.indexOf(el));
 });
 document.addEventListener('pointerdown',e=>{if(!trigger.contains(e.target)&&!list.contains(e.target))close()},true);
 trigger.addEventListener('blur',()=>close());
 window.addEventListener('blur',close);
 window.addEventListener('resize',place);
 document.addEventListener('scroll',e=>{if(e.target!==list)place()},{capture:true,passive:true});
 window.visualViewport?.addEventListener('resize',place);
 window.visualViewport?.addEventListener('scroll',place);
 if(typeof ResizeObserver!=='undefined')new ResizeObserver(place).observe(trigger);
 return {build,sync,close};
})();

function initTopicTools(){
 const top=$('#topicSelect');
 top.innerHTML='<option value="">Leitfrage wählen …</option>'+[...topics.values()].map(t=>'<option value="'+esc(t.id)+'">'+esc(t.name)+'</option>').join('');
 top.onchange=()=>chooseTopic(top.value,true);
 guidePicker.build();
 $('#guidePicker').hidden=!topics.size;
}
function syncGuideMenus(){
 const top=$('#topicSelect'),selected=topics.get(S.sel);
 if(!top||!top.options.length)return;
 top.options[0].textContent=selected?'Auswahl aufheben':'Leitfrage wählen …';
 top.value=selected?selected.id:'';
 top.title=selected?selected.name:'Methodische Leitfrage im Netz auswählen';
 guidePicker.sync();

}
function syncTopicTools(){syncGuideMenus();legendOnly()}
function chooseTopic(id,center=true){
 const guide=topics.get(id);
 if(!guide){
  if(!topics.has(S.sel))return;
  clearSelection();closeSearch();setHash(null,'');paintNetwork();updateDetail();return;
 }
 if(S.sel===id&&!center){
  clearSelection();setHash(null,'');paintNetwork();updateDetail();return;
 }
 if(clusterScope&&clusterOf(id)!==clusterScope)clusterScope='';
 clearSelection(true,S.sel===id);S.sel=id;
 if(center)S.nodeKinds.add('topic');
 if(center&&facetOutsideId!==id&&!activeTopicItems(guide).size){resetPaperFacets();paintFacetControls()}
 closeSearch();makeScene();if(center||(S.localMode&&S.localCompact))showAround(id);
 setHash('topic',id);paintNetwork();updateDetail();
}

function closeSearch(){guidePicker.close();$('#matches').innerHTML='';$('#search').value='';$('#tagDrop').open=false}
function setHash(key,value){const next=key?'#'+key+'='+encodeURIComponent(value):location.pathname+location.search;try{history.replaceState(null,'',next)}catch(error){}}
function clearSelection(retainLocal=false,keepFacetFocus=false){networkCarry=null;if(!keepFacetFocus){retainedFacetFocus=null;facetOutsideId=null}if(!retainLocal)exitLocalView();S.sel=S.hover=S.edge=S.hoverEdge=S.hintVariant=null;S.expanded.clear();S.activeGroups.clear();S.compare.clear();S.allProof=false}
function showAround(id){if(S.localMode&&S.localCompact){frameLocalNodes(1);return}const q=coordinates.get(id);if(q&&S.fit)cameraTo(S.localMode?S.zoom:nativeZoom(),q.x,q.y)}
function selectPaper(id,opts={}){
 if(!papers[id])return;const same=S.sel===id;clearSelection(!same||opts.force,same&&opts.force);
 if(!same||opts.force){S.sel=id;S.expanded.add(id)}
 closeSearch();makeScene();if(S.sel&&opts.center)showAround(id);
 setHash(S.sel?(resourceById[id]?'resource':'paper'):null,id);paintNetwork();updateDetail();
}
function selectApproach(id,opts={}){
 const g=groups.get(id)||methodGroups.get(id);if(!g)return;const same=S.sel===id;clearSelection(!same||opts.force,same&&opts.force);
 if(!same||opts.force){S.sel=id;S.activeGroups.add(id);S.hintVariant=opts.variant||null}
 closeSearch();makeScene();if(S.sel&&opts.center)showAround(id);
 setHash(S.sel?(methodGroups.has(id)?'method':opts.variant?'idea':'approach'):null,opts.variant||id);paintNetwork();updateDetail();
}
function selectItem(id,center=true){
 const i=ideas[id];if(!i)return;
 const block=byItem.get(id)[0];
 if(block)selectApproach(block,{force:true,variant:id,paper:i.paperId,center});else clickItem('paper',i.paperId,true); // without an assignment, its work
}
function selectEdge(id){const e=scene.edges.find(x=>x.id===id);if(!e)return;const hadException=Boolean(facetOutsideId);clearSelection(true);S.edge=id;setHash(null,'');if(hadException)paintNetwork();else highlight();updateDetail()}
// Put every dragged node of both maps back to its computed place (a drag replaces the node's entry in its map).
function resetDraggedNodes(){
 for(const [id,xy] of Object.entries(clusterAtlas.positions))clusterCoordinates.set(id,{x:xy[0],y:xy[1]});
 for(const [id,at] of radialCache?.computed||[])radialCache.positions.set(id,at);
}
function home(readable=false){
 if(readable!==true)readable=false;
 resetDraggedNodes();
 clusterScope='';localDepth=1;clearSelection();activateTopic(null);S.paperColorMode=startPaperMode;savedPaperSelections.year=new Set(periodKeys);savedPaperSelections.tier=new Set(tierKeys);S.nodeKinds=new Set(currentLegendNodeKinds());resetPaperFacets();S.types=new Set(Object.keys(kind));closeSearch();makeScene();fitAll();initLegends();syncTopicTools();
 if(readable)fitAll();
 paintNetwork();updateDetail();setHash(null,'')}
function revealIfHidden(id){
 const target=ideas[id]?ideas[id].paperId:id;
 if(clusterScope&&clusterOf(target)!==clusterScope)clusterScope='';

 revealLegendItem(id);makeScene();syncTopicTools();
 if(!S.tags.size&&!facetEnabled())return;
 const visible=papers[id]||groups.has(id)||methodGroups.has(id)?focusBase.idSet.has(id):ideas[id]&&focusBase.idSet.has(ideas[id].paperId);
 if(!visible){resetPaperFacets();paintFacetControls();makeScene()}
}
function search(){
 const qs=norm($('#search').value.trim()).split(/\s+/).filter(Boolean),query=qs.join(' ');
 if(!qs.length){$('#matches').innerHTML='';return}
 if($('#panel').classList.contains('archActive')){searchArchitecture(qs);return}
 // Hits by rank: the whole query in a name, all words in a name, all words in names, authors and year, all words anywhere.
 const ranks=[[],[],[],[]],match=t=>{const text=norm(t);return qs.every(q=>text.includes(q))};
 function add(names,authorship,others,hit){
  const near=[...names,...authorship];
  const rank=names.some(n=>norm(n).includes(query))?0:names.some(match)?1:match(near.join(' '))?2:match([...near,...others].join(' '))?3:null;
  if(rank!==null)ranks[rank].push(hit);
 }
 for(const m of [...methodGroups.values()].reverse())add([m.name],[],[],['approach',m.id,m.name,'Methodengruppe']);
 for(const r of D.resources)add([r.resource],[r.provider],[r.description,resourceTypes[r.kind].single,...paperTags(r.id)],['resource',r.id,r.resource,resourceTypes[r.kind].single+(r.provider?' · '+r.provider:'')]);
 for(const p of D.papers.slice().sort((a,b)=>orderPapers(a.id,b.id))){
  const label=D.paperLabels[p.id];
  add([label.title,p.title],[p.cite,p.year,...p.authors],[...label.keywords,...label.specificTerms,p.method,p.shortMethod,p.contribution,...paperTags(p.id)],['paper',p.id,label.title,[p.cite,...label.keywords].join(' · ')]);
 }
 for(const t of topics.values())add([t.name],[],[t.task,...t.aliases],['topic',t.id,t.name,topicLabel(t.type)]);
 for(const g of [...groups.values()].sort((a,b)=>b.allPapers.size-a.allPapers.size))add([g.name],[],[...g.tasks,...[...g.ids].map(id=>ideas[id].question)],['approach',g.id,g.name,g.allPapers.size+' '+(g.allPapers.size===1?'Arbeit':'Arbeiten')+(g.tasks.size?' · '+[...g.tasks].join(', '):'')]);
 for(const i of D.ideas)add([i.name],[papers[i.paperId].cite],[],['idea',i.id,i.name,'Umsetzung · '+papers[i.paperId].cite]);
 const opts=ranks.flat();
 $('#matches').innerHTML=opts.length?opts.slice(0,18).map(([t,id,title,cap])=>'<button data-find="'+esc(id)+'" data-kind="'+t+'">'+esc(title)+'<small>'+esc(cap)+'</small></button>').join(''):'<div style="padding:8px">Keine Treffer</div>';
}
function clickItem(cmd,id,fromSearch=false){
 if(['archBlock','archChoice','archPaper'].includes(cmd)){openArchResult(cmd,id);return}
 if(cmd==='resource')cmd='paper';
 if(cmd==='topic'){chooseTopic(id);return}
 if(['paper','approach','idea'].includes(cmd))revealIfHidden(id);
 if(cmd==='paper'){selectPaper(id,{force:fromSearch,center:true});return}
 if(cmd==='approach'){selectApproach(id,{force:fromSearch,center:true});return}
 if(cmd==='idea'){selectItem(id);return}
 if(cmd==='evidence'){S.allProof=!S.allProof;updateDetail();return}
}
let dismissedNode=null,suppressHoverAt=null;
function onNode(id,event){
 if(S.sel===id){
  releaseToNetwork(event);return;
 }
 suppressHoverAt=null;
 dismissedNode=null;
 if(topics.has(id)){chooseTopic(id,false);return}
 if(papers[id])selectPaper(id,{center:true});else selectApproach(id,{center:true});
}
function readRoute(){const qs=new URLSearchParams(location.hash.slice(1));
 if($('#panel').classList.contains('archActive')&&['resource','topic','method','idea','approach','paper','workideas'].some(k=>qs.has(k)))setMapLayout('clusters');
 const rid=qs.get('resource');if(resourceById[rid]){revealIfHidden(rid);selectPaper(rid,{force:true,center:true});return}
 if(topics.has(qs.get('topic'))){chooseTopic(qs.get('topic'));return}const id=qs.get('method')||qs.get('idea')||qs.get('approach')||qs.get('paper')||qs.get('workideas');if(id)revealIfHidden(id);
 if(methodGroups.has(qs.get('method')))selectApproach(qs.get('method'),{force:true,center:true});
 else if(ideas[qs.get('idea')])selectItem(qs.get('idea'));
 else if(groups.has(qs.get('approach')))selectApproach(qs.get('approach'),{force:true,center:true});
 else if(papers[qs.get('paper')||qs.get('workideas')])selectPaper(qs.get('paper')||qs.get('workideas'),{force:true,center:true});else home();
}
function highlightOn(node,edge){
 // A re-render under a stationary pointer can immediately fire another pointerover.
 if((suppressHoverAt&&(node||edge))||(node===dismissedNode&&node)){return}
 dismissedNode=null;
 if(S.hover===node&&S.hoverEdge===edge)return;S.hover=node;S.hoverEdge=edge;highlight()}
const edgeTooltip=document.getElementById('edgeTooltip');
let tipTimer=0,tipEdge=null,tipX=0,tipY=0,tipCrossings=[];

function cancelEdgeTip(){
 clearTimeout(tipTimer);tipTimer=0;tipEdge=null;tipCrossings=[];
 edgeTooltip.hidden=true;
}
function positionEdgeTip(){
 const area=visual.getBoundingClientRect(),b=edgeTooltip.getBoundingClientRect();
 const left=Math.max(5,Math.min(tipX-area.left+13,area.width-b.width-6));
 const after=tipY-area.top+17;
 const top=after+b.height<=area.height-5?after:Math.max(5,tipY-area.top-b.height-12);
 edgeTooltip.style.left=left+'px';edgeTooltip.style.top=top+'px';
}
function showEdgeTip(){
 const edge=tipEdge&&scene.edges.find(e=>e.id===tipEdge);
 if(!edge||S.pointer||S.hoverEdge!==edge.id){cancelEdgeTip();return}
 const pair=edge.pair||literaturePairs.get(pairKey(edge.a,edge.b));
 const evidence=pair?(typeof paperPairEvidence==='function'?paperPairEvidence(pair):[pair.base,...pair.transfers].filter(Boolean)):[];
 const otherRoles=[...new Set(evidence.map(item=>item.t))].filter(t=>t!==edge.t&&S.types.has(t));
 const details=edge.t==='extends'&&evidence.length?[...new Set(evidence.filter(r=>r.t===edge.t).map(evidenceExplanation))].join(' · '):'';
 const extra=(details?'<small>'+esc(details)+'</small>':'')+(otherRoles.length?'<small>Zusätzlich belegt · '+esc(otherRoles.map(t=>kind[t].v).join(', '))+'</small>':'');
 const names=tipCrossings.map(t=>kind[t].v).join(', ');
 edgeTooltip.innerHTML='<strong>'+esc(edgePhrase(edge))+'</strong><span>'+esc(longName(edge.a))+'</span><span><b aria-hidden="true">'+(directional(edge.t)?'→':'↔')+'</b> '+esc(longName(edge.b))+'</span>'+extra+(names?'<small>Weitere Linie am Zeiger · '+esc(names)+'</small>':'');
 edgeTooltip.style.borderLeftColor=kind[edge.t].c;
 edgeTooltip.hidden=false;positionEdgeTip();tipTimer=0;
}
function edgeAtPointer(ev){
 const hit=ev.target.closest('[data-edge]');
 if(!hit)return null;
 // Resolve crossings by the true distance to every displayed polyline. The two
 // paths can overlap under the cursor in a different order than they were drawn.
 const chosen=hit.dataset.edge;
 if(!ev.clientX&&!ev.clientY&&!ev.isTrusted)return {id:chosen,others:[]};
 const {x,y}=world(ev.clientX,ev.clientY),scale=physicalScale(),limit2=(4.6/scale)**2;
 const candidates=[];
 for(const {e,route} of scene.wires){
  const p=route.points;
  let closest=Infinity;
  for(let i=1;i<p.length;i++){
   const a=p[i-1],b=p[i],dx=b[0]-a[0],dy=b[1]-a[1];
   const t=Math.max(0,Math.min(1,((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy||1)));
   const dist=(x-a[0]-t*dx)**2+(y-a[1]-t*dy)**2;
   if(dist<closest)closest=dist;
  }
  if(closest<=limit2)candidates.push({id:e.id,t:e.t,d:Math.sqrt(closest)*scale});
 }
 candidates.sort((u,v)=>u.d-v.d||Number(v.id===chosen)-Number(u.id===chosen)||u.id.localeCompare(v.id));
 const first=candidates[0];if(!first)return {id:chosen,others:[]};
 const others=[...new Set(candidates.slice(1).filter(c=>c.d<.85&&c.d-first.d<.45).map(c=>c.t))];
 return {id:first.id,others};
}
let pendingEdgeTarget=null,restX=0,restY=0;
function hoverAtPointer(e){
 if(S.pointer||e.pointerType==='touch')return;
 const node=e.target.closest('[data-node]'),wire=node?null:e.target.closest('[data-edge]');
 if(node){
  const x=e.clientX,y=e.clientY,id=node.dataset.node;
  if(pendingEdgeTarget===node&&(tipTimer||S.hover===id)&&Math.hypot(x-restX,y-restY)<=5)return;
  cancelEdgeTip();highlightOn(null,null);
  pendingEdgeTarget=node;restX=x;restY=y;
  tipTimer=setTimeout(()=>{
   tipTimer=0;
   if(!S.pointer&&node.isConnected&&document.elementFromPoint(x,y)?.closest('[data-node]')===node)highlightOn(id,null);
  },650);
  return;
 }
 if(!wire){cancelEdgeTip();highlightOn(null,null);return}
 const x=e.clientX,y=e.clientY;
 if(pendingEdgeTarget===wire&&(tipTimer||!edgeTooltip.hidden)&&Math.hypot(x-restX,y-restY)<=5)return;
 cancelEdgeTip();highlightOn(null,null);
 pendingEdgeTarget=wire;restX=x;restY=y;
 tipTimer=setTimeout(()=>{
  tipTimer=0;
  if(S.pointer||!wire.isConnected||document.elementFromPoint(x,y)?.closest('[data-edge]')!==wire)return;
  const hit=edgeAtPointer({target:wire,clientX:x,clientY:y});
  if(!hit)return;
  tipEdge=hit.id;tipCrossings=hit.others;tipX=x;tipY=y;
  highlightOn(null,hit.id);showEdgeTip();
 },650);
}

function ctrlZoom(factor){
 if($('#panel').classList.contains('archActive')){zoomArch('map',factor);return}
 scaleAt(factor,S.cam.x,S.cam.y);
}
$('#more').onclick=()=>ctrlZoom(1.45);$('#less').onclick=()=>ctrlZoom(1/1.45);
$('#home').onclick=()=>{
 if($('#panel').classList.contains('archActive')){resetArchCamera('map');revealArchBlock(null);return}
 home();
};
$('#panel').addEventListener('click',e=>{
 if(!$('#panel').classList.contains('archActive')){if(e.target.closest('[data-fit-arch]'))fitAll();return}
 const choice=e.target.closest('[data-block],[data-choice]'),paper=e.target.closest('[data-arch-paper]'),edge=e.target.closest('[data-relation]');
 if(e.target.closest('[data-fit-arch]')){resetArchCamera('map');resizeArchitecture();return}
 if(paper)toggleArchPaper(paper);
 else if(edge)toggleArchRelation(edge);
 else if(choice)selectArch(choice);
 else if(e.target.closest('[data-surface]')){
  const section=e.target.closest('[data-section]')?.querySelector('[data-block^="section"]');
  if(section)selectArch(section);
  else if(e.target.matches('[data-surface],[data-arch-background]'))clearDiagramSelection();
 }
});
function toggleImmersive(){ // the icon button in the map's corner names its next action
 const on=$('#panel').classList.toggle('immersive'),label=on?'Vollbild schliessen':'Vollbild',button=$('#full');
 button.setAttribute('aria-label',label);button.title=label;button.setAttribute('aria-pressed',String(on));
}
$('#full').onclick=()=>{
 guidePicker.close();
 if($('#panel').classList.contains('archActive')){
  toggleImmersive();
  requestAnimationFrame(()=>{sizeMapWindow();resizeArchitecture()});return;
 }
 const oldScale=physicalScale(),pt=S.cam,wasFit=Math.abs(S.zoom-1)<.02;toggleImmersive();requestAnimationFrame(()=>{sizeMapWindow();fitBounds();if(wasFit)fitAll();else cameraTo(nativeZoom()*oldScale,pt.x,pt.y);paintNetwork()})};
// Keep the intrinsically sized popup aligned with its trigger, inside the panel.
const methodsDrop=$('#tagDrop'), methodsMenu=$('#tags');
function alignMethodsMenu(){
 if(!methodsDrop.open)return;
 const trigger=methodsDrop.getBoundingClientRect(), panel=$('#panel').getBoundingClientRect();
 const left=Math.max(2,panel.left+2), right=Math.min(document.documentElement.clientWidth-2,panel.right-2);
 methodsMenu.style.setProperty('--methods-available',Math.max(0,right-left)+'px');
 const x=Math.max(left,Math.min(trigger.left,right-methodsMenu.offsetWidth));
 methodsMenu.style.setProperty('--methods-offset',(x-trigger.left)+'px');
}
methodsDrop.addEventListener('toggle',alignMethodsMenu);
window.addEventListener('resize',alignMethodsMenu);
if(typeof ResizeObserver!=='undefined'){
 const methodsObserver=new ResizeObserver(alignMethodsMenu);
 for(const el of [methodsMenu,methodsDrop,$('#panel .toolbar')])methodsObserver.observe(el);
}
$('#search').oninput=search;$('#search').onkeydown=e=>{if(e.key==='Escape'){e.stopPropagation();closeSearch();$('#search').blur()}if(e.key==='Enter'){const first=$('#matches button');if(first)first.click()}};
document.addEventListener('click',ev=>{const t=ev.target,find=t.closest('[data-find]'),call=t.closest('[data-cmd]');
 if(t.closest('[data-carry-back]')){setMapLayout('architecture');return}
 if(call&&t.closest('#info')&&$('#panel').classList.contains('archActive')){
  const target=call.dataset.val,cmd=call.dataset.cmd;
  if(cmd==='paper'&&originalWorks[target]&&stageKeysForPaper(target).length){openArchResult('archPaper',target);return}
  if(['paper','resource','approach','idea','topic'].includes(cmd)){
   setMapLayout('clusters');clickItem(cmd,target,true);focusPaperDetail();return;
  }
 }
 if(t.closest('[data-show-detail]')){if($('#panel').classList.contains('immersive'))$('#full').click();$('#info').scrollIntoView({block:'start'});$('#info').focus({preventScroll:true});return}
 if(!t.closest('#tagDrop'))$('#tagDrop').open=false;
 if(find){clickItem(find.dataset.kind,find.dataset.find,true);return}if(call){clickItem(call.dataset.cmd,call.dataset.val);return}if(!t.closest('.searchWrap'))$('#matches').innerHTML='';
});
svg.addEventListener('pointerdown',e=>{
 if(e.button!==0)return;cancelEdgeTip();const n=e.target.closest('[data-node]'),edge=n?null:edgeAtPointer(e),id=n?n.getAttribute('data-node'):null;
 S.pointer={id,edge:edge?.id||null,startX:e.clientX,startY:e.clientY,world:world(e.clientX,e.clientY),pos:id?Object.assign({},coordinates.get(id)):null,cam:Object.assign({},S.cam),moved:false};
 if(svg.setPointerCapture){try{svg.setPointerCapture(e.pointerId)}catch(err){}}
});
svg.addEventListener('pointerover',hoverAtPointer);
svg.addEventListener('pointerleave',()=>{cancelEdgeTip();if(!S.pointer)highlightOn(null,null)});
window.addEventListener('scroll',cancelEdgeTip,{passive:true,capture:true});
svg.addEventListener('wheel',cancelEdgeTip,{passive:true});
svg.addEventListener('pointermove',e=>{
 if(suppressHoverAt&&Math.hypot(e.clientX-suppressHoverAt.x,e.clientY-suppressHoverAt.y)>1){
  suppressHoverAt=null;

 }
 const d=S.pointer;if(!d){hoverAtPointer(e);return}const dx=e.clientX-d.startX,dy=e.clientY-d.startY;if(!d.moved&&Math.hypot(dx,dy)<4)return;
 d.moved=true;visual.classList.add('dragging');const rect=svg.getBoundingClientRect(),vr=svg.viewBox.baseVal;
 const wx=dx*vr.width/rect.width,wy=dy*vr.height/rect.height;
 if(d.id){coordinates.set(d.id,{x:d.pos.x+wx,y:d.pos.y+wy});schedulePaint()}
 else{S.cam={x:d.cam.x-wx,y:d.cam.y-wy};applyCamera()}
});
svg.addEventListener('pointerup',e=>{const d=S.pointer;if(!d)return;S.pointer=null;visual.classList.remove('dragging');if(svg.hasPointerCapture&&svg.hasPointerCapture(e.pointerId))try{svg.releasePointerCapture(e.pointerId)}catch(err){}
 if(d.moved){if(!d.id)lastReadingCenter={x:S.cam.x,y:S.cam.y};return}if(d.id){onNode(d.id,e);return}if(d.edge)selectEdge(d.edge);else releaseToNetwork(e);
});
svg.addEventListener('pointercancel',()=>{S.pointer=null;visual.classList.remove('dragging')});
svg.addEventListener('wheel',e=>{if(!(e.ctrlKey||e.metaKey)||!e.deltaY)return;e.preventDefault();const a=world(e.clientX,e.clientY);scaleAt(e.deltaY>0?1/1.14:1.14,a.x,a.y)},{passive:false});
svg.addEventListener('focusin',e=>{const n=e.target.closest('[data-node]');if(n)highlightOn(n.dataset.node,null)});
svg.addEventListener('focusout',()=>highlightOn(null,null));
svg.addEventListener('keydown',e=>{const n=e.target.closest('[data-node]');if(n&&(e.key==='Enter'||e.key===' ')){e.preventDefault();onNode(n.dataset.node)}});
svg.addEventListener('click',e=>{if(e.detail!==0)return;const n=e.target.closest('[data-node]'),k=e.target.closest('[data-edge]');if(n)onNode(n.dataset.node,e);else if(k)selectEdge(k.dataset.edge);else releaseToNetwork(e)});
window.addEventListener('hashchange',readRoute);
// Reflow can resize the SVG after a filter has been used. Keep the map's
// centre and CSS pixels per world unit independent of the current subset.
let compactResizeFrame=0;
function refreshMapFrame(){
 if($('#panel').classList.contains('archActive'))return;
 if(!S.fit||!S.cam)return;
 if(S.localMode&&S.localCompact&&localPositions){
  const previous=neighborEllipseMaps.get(localPositions)?.aspect,v=viewport();
  if(previous&&Math.abs(Math.log((v.w/v.h)/previous))>.08){
   if(!compactResizeFrame)compactResizeFrame=requestAnimationFrame(()=>{
    compactResizeFrame=0;
    if(S.localMode&&S.localCompact){localPositionKey=null;updateLocalView(true)}
   });
   return;
  }
 }
 applyCamera();
 if(mapLayoutMode==='radial'&&!S.localMode)drawClusterRegions();
}
window.addEventListener('resize',()=>{sizeMapWindow();refreshMapFrame()});
if(typeof ResizeObserver!=='undefined'){
 const mapFrameObserver=new ResizeObserver(()=>requestAnimationFrame(refreshMapFrame));
 mapFrameObserver.observe(svg);
}
document.addEventListener('keydown',e=>{if(e.key==='Escape'){if($('#panel').classList.contains('immersive'))$('#full').click();else if(document.activeElement?.closest('input,details.drop')){closeSearch()}else if($('#panel').classList.contains('archActive')){revealArchBlock(null);closeSearch()}else{releaseToNetwork();closeSearch()}}});

// Each node keeps its real graph identity. Only its spatial position changes.
let radialCache=null;
function radialAtlas(){
 if(radialCache)return radialCache;
 const ids=[...clusterCoordinates.keys()],level=new Map(),parents=new Map(),subgroups=new Set();
 // The work rings follow the project's tiers: one per tier with works in the tiers' order, then one for the works
 // without a defined tier if there are any. They share the span the work rings take outside the blocks, so the frame
 // keeps its size; without tiers the works split by their core flag into an inner ring of core works and an outer ring.
 const known=new Set(U.tiers.map(t=>t.code)),tierOf=id=>known.size?(known.has(D.paperTiers[id])?D.paperTiers[id]:''):papers[id].core?'core':'';
 const works=ids.filter(id=>!topics.has(id)&&!methodGroups.has(id)&&!groups.has(id)&&!resourceById[id]);
 const rings=[...(known.size?known:['core']),''].filter(code=>works.some(id=>tierOf(id)===code)),step=(1.035-.620+.014)/Math.max(1,rings.length);
 const bands=[[.060,.194],[.217,.320],[.336,.375],[.393,.600],...rings.map((_,i)=>[.620+i*step,.620+(i+1)*step-.014]),[1.048,1.103]],stretch=1.58;
 const bandOf=new Map(rings.map((code,i)=>[code,4+i])),resourceBand=bands.length-1;
 const ringKinds=bands.map((_,i)=>i<4?'hierarchy':i<resourceBand?'work':'resource');
 const ordered=Object.values(clusterAtlas.groups);
 const sectors=ordered.map(c=>({key:c.key,label:c.label,color:c.color,bins:bands.map(()=>[])}));
 const bySector=new Map(sectors.map(s=>[s.key,s]));
 function connect(id,parent){if(!parents.has(id))parents.set(id,new Set());parents.get(id).add(parent);}
 for(const [guide,paths] of Object.entries(methodPaths))for(const path of paths){
  let prior=guide;
  for(const id of path){connect(id,prior);if(methodGroups.has(id)&&methodGroups.has(prior))subgroups.add(id);prior=id;}
 }
 for(const e of membership.concat(componentEdges))connect(e.a,e.b);
 for(const e of resourceEdges)connect(e.resourceId,e.workId);
 for(const id of ids){
  const band=topics.has(id)?0:methodGroups.has(id)?(subgroups.has(id)?2:1):groups.has(id)?3:resourceById[id]?resourceBand:bandOf.get(tierOf(id));
  level.set(id,band);bySector.get(clusterOf(id)).bins[band].push(id);
 }
 const weights=sectors.map(s=>7+s.bins.reduce((sum,b,i)=>sum+b.length*(i===0?1.25:i===4?1.1:1),0));
 let boundary=-Math.PI*.5;
 for(let i=0;i<sectors.length;i++){
  const s=sectors[i];s.start=boundary;boundary+=2*Math.PI*weights[i]/weights.reduce((x,y)=>x+y,0);s.end=boundary;
 }
 const metrics=new Map(ids.map(id=>[id,labelMetrics(id)]));
 function fractional(x){return x-Math.floor(x);}
 function setSeed(id){let h=17;for(const ch of id)h=(h*31+ch.charCodeAt(0))>>>0;return h/4294967296;}
 function slots(R){
  const positions=new Map(),angles=new Map(),radii=new Map(),cells=new Map();
  const cellSize=220;
  function bins(b,action){
   for(let col=Math.floor(b.l/cellSize);col<=Math.floor(b.r/cellSize);col++){
    for(let row=Math.floor(b.t/cellSize);row<=Math.floor(b.b/cellSize);row++){
     if(action(col+','+row)===false)return false;
    }
   }
   return true;
  }
  function free(b){return bins(b,key=>{
   for(const a of cells.get(key)||[])if(a.l<b.r&&a.r>b.l&&a.t<b.b&&a.b>b.t)return false;
  });}
  for(let k=0;k<bands.length;k++)for(const s of sectors){
   const span=s.end-s.start;
   const parentAngle=id=>{
    const ps=[...(parents.get(id)||[])].filter(p=>angles.has(p)&&clusterOf(p)===s.key);
    if(!ps.length)return s.start+span*(.05+.9*setSeed(id));
    const primary=resourceById[id]&&resourceById[id].work;
    if(primary&&ps.includes(primary))return angles.get(primary);
    return ps.reduce((v,p)=>v+angles.get(p),0)/ps.length;
   };
   const ids=s.bins[k].slice().sort((a,b)=>parentAngle(a)-parentAngle(b)||a.localeCompare(b));
   const lo=bands[k][0],hi=bands[k][1];
   for(let j=0;j<ids.length;j++){
    const id=ids[j],m=metrics.get(id),rr=nodeR(id),seed=setSeed(id),ideal=s.start+span*((j+.5)/ids.length),anchor=(parentAngle(id)+2*ideal)/3;
    let best=null,bestCost=Infinity;
    for(let q=0;q<480;q++){
     // Low-discrepancy angular and depth samples spread each level continuously within its band.
     const u=fractional(.5+q*.61803398875+seed*.381),v=fractional(.23+q*.754877666+j*.41421356+seed);
     const nearAngle=anchor+(u-.5)*span*(q<80?.30:q<215?.70:1.9);
     const pad=Math.min(span*.055,29/(R*lo));
     const angle=Math.max(s.start+pad,Math.min(s.end-pad,nearAngle));
     const rho=(lo+(hi-lo)*v)*R,x=stretch*rho*Math.cos(angle),y=rho*Math.sin(angle),right=Math.cos(angle)>=0;
     const dx=rr+12,h=Math.max(m.h,rr*2),b={l:x+(right?-rr:-dx-m.w)-13,r:x+(right?dx+m.w:rr)+13,t:y-h/2-12,b:y+h/2+12};
     const c=Math.abs(angle-anchor)/span+.095*Math.abs(v-fractional(j*.61803398875+.27));
     if(c<bestCost&&free(b)){best={x,y,b,angle,rho};bestCost=c;}
     if(q===65&&best||q===165&&best)break;
    }
    if(!best)return null;
    positions.set(id,{x:best.x,y:best.y});angles.set(id,best.angle);radii.set(id,best.rho);
    bins(best.b,key=>{if(!cells.has(key))cells.set(key,[]);cells.get(key).push(best.b);});
   }
  }
  return {positions,radii,angles};
 }
 let radius=2300,placed=null;
 while(!placed){placed=slots(radius);if(!placed)radius=Math.ceil(radius*1.12);}
 radialCache={...placed,computed:new Map(placed.positions),level,parents,sectors,bands,ringKinds,radius,stretch};return radialCache;
}
function radialLocations(nodes){
 const a=radialAtlas(),out=new Map();
 for(const n of nodes){
  const m=labelMetrics(n.id),right=n.x>=0,x=right?n.x+nodeR(n.id)+12:n.x-nodeR(n.id)-12-m.w;
  out.set(n.id,{...m,align:right?'start':'end',visible:true,box:{x,y:n.y-m.h/2,w:m.w,h:m.h}});
 }
 return out;
}
let radialBackgroundKey='';
function radialBackground(){
 const a=radialAtlas(),layer=$('#clusterBands'),scale=physicalScale(),R=a.radius,stretch=a.stretch;
 const visible=new Set(scene.ids.map(clusterOf)),overview=scale<.36&&!clusterScope&&!S.localMode;
 const size=clusterNameSize(scale);
 const view=svg.viewBox.baseVal,wide=viewport().w>=740;
 const key=[R,Math.round(scale*1000),wide,Math.round(view.x*scale),Math.round(view.y*scale),Math.round(view.width*scale),Math.round(view.height*scale),[...visible].join('/')].join('|');
 if(key===radialBackgroundKey&&layer.getAttribute('data-radial')==='true')return;
 radialBackgroundKey=key;clusterDrawKey='';layer.setAttribute('data-radial','true');
 const xy=(r,ang)=>[stretch*r*Math.cos(ang),r*Math.sin(ang)];
 const sectors=a.sectors.filter(s=>visible.has(s.key)),out=[];
 const outer=R*1.147;
 for(const s of sectors){
  const b=xy(outer,s.start),e=xy(outer,s.end);
  out.push('<path data-radial-sector="'+esc(s.key)+'" d="M0 0L'+b.join(' ')+'A'+outer*stretch+' '+outer+' 0 0 1 '+e.join(' ')+'Z" fill="'+s.color+'" fill-opacity=".048" stroke="'+s.color+'" stroke-opacity=".22" stroke-width=".8" vector-effect="non-scaling-stroke"/>');
 }
 for(const [i,end] of a.bands.slice(1).map((range,i)=>[i,(range[0]+a.bands[i][1])/2])){ // the outer edge of band i
  out.push('<ellipse data-radial-ring="'+a.ringKinds[i]+'" cx="0" cy="0" rx="'+R*end*stretch+'" ry="'+R*end+'" fill="none" stroke="var(--graph-radial-ring)" stroke-opacity=".38" stroke-width=".65" stroke-dasharray="3 5" vector-effect="non-scaling-stroke"/>');
 }
 // Sector names are only shown on the overall map. Exact node names stay accessible on zoom or focus.
 if(overview&&wide){
  const radialLabels=radialLocations(scene.nodes),occupied=[],inset=4/scale,pad=4/scale;
  for(const n of scene.nodes){
   const b=radialLabels.get(n.id).box,r=nodeR(n.id);
   occupied.push({x:Math.min(n.x-r,b.x),y:Math.min(n.y-r,b.y),r:Math.max(n.x+r,b.x+b.w),b:Math.max(n.y+r,b.y+b.h)});
  }
  const bounds={x:view.x+inset,y:view.y+inset,r:view.x+view.width-inset,b:view.y+view.height-inset};
  const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
  for(const s of sectors){
   const mid=(s.start+s.end)/2,dir=Math.cos(mid)>=0?1:-1;
   const words=themeLines(s.label,150/scale,size),lineHeight=size*1.12;
   const w=Math.max(...words.map(word=>themeTextCanvas.measureText(word).width))+2*pad,h=words.length*lineHeight+2*pad;
   let best=null,cost=Infinity;
   for(const add of [5,16,32,52,82,118])for(const delta of [0,.07,-.07,.15,-.15,.25,-.25,.39,-.39]){
    const angle=mid+delta,p=xy(outer+add/scale,angle);
    // Side captions extend outward. Near noon and six, also try a centered two-line caption.
    for(const anchor of [dir,0]){
     const x=clamp(p[0]+(anchor===1?0:anchor===-1?-w:-w/2),bounds.x,bounds.r-w);
     const y=clamp(p[1]-h/2,bounds.y,bounds.b-h),box={x,y,r:x+w,b:y+h};
     if(x+w>bounds.r+.1||y+h>bounds.b+.1||occupied.some(q=>q.x<box.r&&q.r>box.x&&q.y<box.b&&q.b>box.y))continue;
     const px=clamp(p[0],x,x+w),py=clamp(p[1],y,y+h);
     const score=add+Math.abs(delta)*100+Math.hypot(px-p[0],py-p[1])*scale+(anchor===0?8:0);
     if(score<cost){best=box;cost=score;}
    }
   }
   if(!best)continue;occupied.push(best);
   const tx=(best.x+best.r)/2,ty=best.y+pad+size;
   out.push('<text data-radial-title="'+esc(s.key)+'" x="'+tx+'" y="'+ty+'" text-anchor="middle" font-size="'+size+'" font-weight="650" fill="'+s.color+'" stroke="var(--graph-cluster-halo)" stroke-width="'+size*.26+'" paint-order="stroke">'+words.map((word,i)=>'<tspan x="'+tx+'" y="'+(ty+lineHeight*i)+'">'+esc(word)+'</tspan>').join('')+'</text>');
  }
 }
 layer.innerHTML=out.join('');
}
/* Architecture tab: the project's extension `GRAPH.architecture` (absent: no tab).
   Both diagrams stand from the start; a stage fades what it lacks and marks what it adds. Module ids, variant choices
   `<module>-<index>`, sections `section<i>`; a `when` holds when its modules show and its choices are chosen
   (project_architecture). Project texts and the SVG labels stay as authored. */
const ARCH=GRAPH.architecture;
const archDoc=ARCH||{modules:{},core:[],requires:{},choice_requires:{},variants:{},sections:[],stages:[],manual_only:[],basis:{},project:{}};
const archModules=archDoc.modules,archVariants=archDoc.variants,archSections=archDoc.sections;
const archStageConfig={core:archDoc.core,requires:archDoc.requires,stages:archDoc.stages,manual_only:archDoc.manual_only,
 groups:archSections.map(s=>({title:s.menu||s.title,ids:s.modules}))};
const archDetailCopy={base:archDoc.base?.copy,...archDoc.manual_copy,...Object.fromEntries(archDoc.stages.map(s=>[s.id,s.copy]))};
const archRoot=$('#architectureView');
let architectureBlock=null,openPublication=null,retainedArchPaper=null;
let archPaperFilters={year:new Set(periodKeys),tier:new Set(tierKeys.filter(k=>tierStatus[k].core||k==='tier'))};
let networkFilters=null;
function readPaperFilters(){
 const modes={year:new Set(savedPaperSelections.year),tier:new Set(savedPaperSelections.tier)};
 modes[S.paperColorMode]=new Set(paperModeKeys[S.paperColorMode].filter(k=>S.nodeKinds.has(k)));
 return modes;
}
function usePaperFilters(modes,mode){
 for(const key of ['year','tier']){
  savedPaperSelections[key]=new Set(modes[key]);
  for(const type of paperModeKeys[key])S.nodeKinds.delete(type);
 }
 S.paperColorMode=mode;
 for(const type of modes[mode])S.nodeKinds.add(type);
}
let activeVariant=null,openArchEdge=null;
const archEdgeSelection=new Set();
const archRelations=['extends','compares','cites'];
const archStageCore=new Set(archStageConfig.core);
const archStageIds=Object.keys(archModules);
const archStageChoices=Object.entries(archVariants).flatMap(([key,vs])=>vs.map((v,i)=>key+'-'+i));
const archStagePresets=[...archStageConfig.stages,{
 id:'all',label:'Gesamtansicht',ids:archStageIds,visible_choices:archStageChoices,
 added:archStageConfig.manual_only.slice(),added_choices:[],description:archDoc.all_description
}];
const archStageState={base:'all',modules:new Set(archStageIds),choices:new Set(archStageChoices)};

function archWhen(w){
 return !w||((w.has||[]).every(archStageHas)&&!(w.lacks||[]).some(archStageHas)&&(w.choices||[]).every(archStageChoiceHas)
  &&!(w.no_choices||[]).some(archStageChoiceHas)&&(!w.any_choices?.length||w.any_choices.some(archStageChoiceHas)));
}
// The value of `field` of the first entry whose condition holds.
function archPick(list,field){return (list||[]).find(e=>e[field]!==undefined&&archWhen(e.when))?.[field]}
function archSemanticLabel(id,fallback){
 return archModules[id]?.title||fallback||archModules[id]?.label||id;
}
function archSemanticDescription(id){
 const text=archPick(archModules[id]?.overrides,'purpose');
 if(text!==undefined)return text.replace('{choices}',stageScopesForBlock(id).map(key=>archVariants[id][Number(key.split('-')[1])][0]).join(', '));
 return archModules[id]?.purpose||'';
}
function archSemanticSectionTitle(index){
 const section=archSections[Number(String(index).replace(/^section/,''))];
 return archPick(section?.titles,'text')||section?.title||'';
}
function archChoiceGate(choice){return (archDoc.choice_requires?.[choice]||[]).every(archStageHas)}
function archSemanticChoiceAvailable(choice){
 return archStageHas(choice.split('-')[0])&&archChoiceGate(choice);
}
function archSemanticGuidance(id){
 return archPick(archModules[id]?.overrides,'guidance')||archModules[id]?.guidance;
}
function archSemanticProject(id,choice){
 if(choice)return archDoc.project[choice];
 return archPick(archModules[id]?.overrides,'project')??archDoc.project[id];
}

function archStageHas(key){
 return archStageState.modules.has(key);
}
function archStageChoiceHas(choice){
 return archSemanticChoiceAvailable(choice)&&archStageState.choices.has(choice);
}
function archStagePartHas(index){
 return !!archSections[Number(String(index).replace(/^section/,''))]?.modules.some(archStageHas);
}
function archStagePresetLabel(preset){
 return preset.id==='all'?preset.label:preset.id+' · '+preset.label;
}
function archStageCloseToPreset(preset){
 return archStageState.modules.size===preset.ids.length&&preset.ids.every(archStageHas)
  &&archStageChoices.every(c=>archStageChoiceHas(c)===preset.visible_choices.includes(c));
}
function archStageSetModule(id,on,altered){
 const pending=[id],seen=new Set();
 while(pending.length){
  const key=pending.pop();
  if(seen.has(key))continue;
  seen.add(key);
  if(on){
   if(!archStageHas(key)){archStageState.modules.add(key);altered.add(key);}
   pending.push(...(archStageConfig.requires[key]||[]));
  }else{
   if(archStageCore.has(key))continue;
   if(archStageState.modules.delete(key))altered.add(key);
   for(const [other,required] of Object.entries(archStageConfig.requires)){
    if(required.includes(key))pending.push(other);
   }
  }
 }
}
function archStageToggleMarkup(id){
 const core=archStageCore.has(id);
 const name=esc(archSemanticLabel(id)),desc=esc(archSemanticDescription(id));
 const control=core
  ?'<span class="archFixedModule" data-stage-core="'+esc(id)+'" title="'+desc+'"><span>'+name+'</span></span>'
  :'<label class="archStageModule" title="'+desc+'"><input type="checkbox" data-stage-module="'+esc(id)+'"><span>'+name+'</span></label>';
 const variants=(archVariants[id]||[]).map((v,i)=>{
  const choice=id+'-'+i;
  return '<label class="archStageChoice" title="'+esc(v[1])+'"><input type="checkbox" data-stage-choice="'+esc(choice)+'" aria-label="'+esc(archSemanticLabel(id)+' · '+v[1])+'"><span>'+esc(v[0])+'</span></label>';
 }).join('');
 return '<div class="archStageModuleRow">'+control+(variants?'<div class="archStageChoices" role="group" aria-label="Alternativen für '+name+'">'+variants+'</div>':'')+'</div>';
}
function archStageGroupOptions(group){
 return group.ids.filter(id=>!archStageCore.has(id));
}
function archStageGroupChoices(group){
 const modules=archStageGroupOptions(group);
 return archStageChoices.filter(c=>modules.includes(c.split('-')[0])&&archChoiceGate(c));
}
function archStageDependencyHint(){
 return (archDoc.hints||[]).filter(hint=>archWhen(hint.when)).map(hint=>hint.text).join(' ');
}
// Reserve the tallest real stage header at this width. Stage descriptions may
// wrap differently, while the diagram below keeps the same screen origin.
let archMeasuredHeaderWidth=0;
function measureFixedArchHeader(){
 const header=document.getElementById('archFixedHeader'),width=header?.clientWidth||0;
 if(!width||width===archMeasuredHeaderWidth)return;
 archMeasuredHeaderWidth=width;
 // The permanent stage-detail panel lives below the map. The intrinsic
 // chooser sizer in the fixed toolbar already accounts for every stage name.
 header.style.minHeight='';
 header.style.minHeight=Math.ceil(header.getBoundingClientRect().height)+'px';
}

const archSignalsByScope=Object.fromEntries(archStageConfig.manual_only.map(id=>[id,id]));
for(const stage of archStageConfig.stages){
 for(const key of [...stage.added,...stage.added_choices])archSignalsByScope[key]=stage.id;
}
function archDetailsScopeLabel(id){
 const [block,index]=id.split('-');
 if(index!==undefined)return archVariants[block]?.[Number(index)]?.[0]||id;
 return archSemanticLabel(block,archModules[block]?.name||id);
}
function archDetailStageScopes(stage){
 const blocks=stage.added||[];
 return [...blocks,...(stage.added_choices||[]).filter(choice=>!blocks.includes(choice.split('-')[0]))];
}
function archDetailsDiff(preset){
 const baseModules=new Set(preset.ids),baseChoices=new Set(preset.visible_choices),active=[],removed=[];
 for(const module of archStageIds){
  const enabled=archStageHas(module),was=baseModules.has(module);
  if(enabled!==was)(enabled?active:removed).push(module);
  if(!enabled)continue;
  for(let i=0;i<(archVariants[module]||[]).length;i++){
   const key=module+'-'+i,value=archStageChoiceHas(key);
   if(!was){if(value)active.push(key);continue;}
   if(value!==baseChoices.has(key))(value?active:removed).push(key);
  }
 }
 return {active,removed};
}
// A flow's figure and copy; a stage's row opens with its question and closes with its «Wichtig, wenn …» line.
function archDetailRow(id,stage){
 const figure=ARCH.figures[id]||ARCH.figures[archStageConfig.stages[0].id];
 return '<div class="archDetailRow" data-detail-flow="'+esc(id)+'">'+(stage?.question?'<p class="archStageQuestion">'+esc(stage.question)+'</p>':'')+
  '<div class="funcFigure">'+figure+'</div><p>'+esc(archDetailCopy[id])+'</p>'+(stage?.important_when?'<p class="archStageImportant">'+esc(stage.important_when)+'</p>':'')+'</div>';
}
function archDetailActiveFlow(scope){
 const [key,index]=scope.split('-');
 const variants=archVariants[key]||[];
 if(index===undefined&&variants.length){
  const first=variants.findIndex((_,i)=>archStageChoiceHas(key+'-'+i));
  if(first<0)return null;
  scope=key+'-'+first;
 }
 return archSignalsByScope[scope];
}
function archDetailChangeList(kind,ids){
 if(!ids.length)return '';
 return '<div class="archDetailChanges"><strong>'+esc(kind)+'</strong><span>'+ids.map(key=>esc(archDetailsScopeLabel(key))).join(' · ')+'</span></div>';
}
// The lower lane diagram: a node's title as the selection names it, wrapped at its natural size.
function archLaneTitle(text,label){
 const sp=text.querySelectorAll('tspan');const at=label.lastIndexOf(' ',17),cut=at>0?at:label.indexOf(' ');
 if(sp.length===2&&label.length>17&&cut>0){sp[0].textContent=label.slice(0,cut);sp[1].textContent=label.slice(cut+1);sp[0].setAttribute('dy','0');}
 else if(sp.length===2){sp[0].textContent=label;sp[1].textContent='';sp[0].setAttribute('dy','7.5');}
 else if(sp.length){sp[0].textContent=label;}
}
function renderArchStageSummary(preset,matching){
 const root=document.getElementById('archStageDetails');
 const all=preset.id==='all';
 const diff=matching?{active:[],removed:[]}:archDetailsDiff(preset);
 const sig=[preset.id,matching,...diff.active,'-',...diff.removed].join('|');
 if(root.dataset.signature===sig)return;
 root.dataset.signature=sig;
 root.dataset.stage=matching?preset.id:'custom';
 root.dataset.base=preset.id;
 const title=document.getElementById('archStageDetailsTitle'),content=document.getElementById('archStageDetailsBody');
 const baseName=all?'Gesamtansicht':preset.id+' · '+preset.label;
 title.textContent=matching?baseName:'Eigene Auswahl · Basis '+baseName;
 let overview=document.getElementById('builtDiagram');
 if(!overview){
  overview=document.createElement('div');overview.id='builtDiagram';root.insertBefore(overview,title);
  overview.innerHTML='<h2>Architektur im Aufbau</h2><div class="builtScroll"></div>';overview.lastElementChild.innerHTML=ARCH.lanes.svg;
 }
 for(const [id,texts] of Object.entries(ARCH.lanes.titles)){
  const label=archPick(texts,'text'),text=overview.querySelector('.node[data-parts="'+id+'"] text');
  if(label!==undefined&&text)archLaneTitle(text,label);
 }
 for(const part of overview.querySelectorAll('[data-parts]')){
  const ids=part.dataset.parts.split(' '),key=ids.join(' ');
  const on=ids.every(archStageHas)&&!ARCH.lanes.hidden.some(rule=>rule.parts===key&&archWhen(rule.when));
  part.classList.toggle('ghost',!on);part.style.visibility=(on||part.classList.contains('node'))?'visible':'hidden';
  part.classList.toggle('fresh',matching&&ids.some(id=>(preset.added||[]).includes(id)||(ids.length===1&&(preset.added_choices||[]).some(v=>v.split('-')[0]===id))));
 }
 for(const c of overview.querySelectorAll('.cluster'))c.classList.toggle('ghost',!c.dataset.members.split(' ').some(archStageHas));
 if(matching&&!all){
  content.innerHTML=archDetailRow(preset.id,preset);
  return;
 }
 if(matching){
  content.innerHTML=archStageConfig.manual_only.map(id=>archDetailRow(id)).join('');
  return;
 }
 const refsByFlow=new Map();
 for(const scope of diff.active){
  const id=archDetailActiveFlow(scope);
  if(!id)continue;
  if(!refsByFlow.has(id))refsByFlow.set(id,[]);
  refsByFlow.get(id).push(scope);
 }
 if(!refsByFlow.size){
  // An edited preset may remove the selected experiment entirely. The mechanical
  // base remains available and supplies a true path for such subtractive edits.
  const refs=archDetailStageScopes(preset).filter(scope=>scope.includes('-')?archStageChoiceHas(scope):archStageHas(scope));
  if(!all&&refs.length&&refs.some(archDetailActiveFlow)&&!(preset.added||[]).some(scope=>!archStageHas(scope))){
   const usable=refs.map(archDetailActiveFlow).filter(Boolean);
   const id=usable.includes(preset.id)?preset.id:usable[0];
   refsByFlow.set(id,refs);
  }
  else if(all&&refs.some(ref=>archStageConfig.manual_only.includes(ref)))for(const ref of refs.filter(r=>archStageConfig.manual_only.includes(r)))refsByFlow.set(ref,[ref]);
  else refsByFlow.set('base',archDoc.base.scopes.filter(archStageHas));
 }
 const rows=[...refsByFlow.keys()].map(id=>archDetailRow(id));
 let html=archDetailChangeList('Eingeblendet',diff.active)+archDetailChangeList('Ausgeblendet',diff.removed)+rows[0];
 if(rows.length>1)html+='<details class="archMoreFlows"><summary>Weitere Signalwege ('+(rows.length-1)+')</summary>'+rows.slice(1).join('')+'</details>';
 content.innerHTML=html;
}

function updateArchStageControls(note=''){
 const panel=document.getElementById('archStageControls');
 const i=archStagePresets.findIndex(p=>p.id===archStageState.base),preset=archStagePresets[i];
 const matching=archStageCloseToPreset(preset);
 renderArchStageSummary(preset,matching);
 const picker=document.getElementById('archStageSelect');
 const custom=picker.querySelector('option[value="custom"]');
 custom.hidden=matching;
 custom.textContent='Eigene Auswahl · '+(preset.id==='all'?preset.label:preset.id);
 picker.value=matching?preset.id:'custom';
 document.getElementById('archStageValue').textContent=picker.selectedOptions[0].text;
 picker.title=matching?preset.description+(preset.important_when?'\n\n'+preset.important_when:''):'Angepasst auf Basis von '+archStagePresetLabel(preset);
 const prev=document.getElementById('archStagePrev'),next=document.getElementById('archStageNext');
 const previousStage=adjacentArchStage(i,-1),nextStage=adjacentArchStage(i,1);
 prev.disabled=!previousStage;next.disabled=!nextStage;
 prev.title=previousStage?'Zurück zu '+archStagePresetLabel(previousStage):'Erste Entwicklungsstufe';
 next.title=nextStage?'Weiter zu '+archStagePresetLabel(nextStage):'Keine weitere Entwicklungsstufe';
 prev.setAttribute('aria-label',prev.title);
 next.setAttribute('aria-label',next.title);
 panel.dataset.preset=matching?preset.id:'custom';
 panel.dataset.base=preset.id;
 for(const input of panel.querySelectorAll('[data-stage-module]')){
  const id=input.dataset.stageModule;
  input.checked=archStageHas(id);
  input.parentElement.title=archSemanticDescription(id);
  input.nextElementSibling.textContent=archSemanticLabel(id);
 }
 for(const input of panel.querySelectorAll('[data-stage-choice]')){
  const choice=input.dataset.stageChoice;
  input.disabled=!archSemanticChoiceAvailable(choice);input.checked=archStageChoiceHas(choice);
 }
 for(const input of panel.querySelectorAll('[data-stage-group]')){
  const group=archStageConfig.groups[Number(input.dataset.stageGroup.replace('section',''))];
  const ids=archStageGroupOptions(group),choices=archStageGroupChoices(group);
  const count=ids.filter(archStageHas).length+choices.filter(archStageChoiceHas).length;
  input.checked=count===ids.length+choices.length;
  input.indeterminate=count>0&&!input.checked;
 }
 const dependency=document.getElementById('archStageDependency');
 dependency.textContent=archStageDependencyHint();dependency.hidden=!dependency.textContent;
 const status=archStageState.modules.size+' von '+archStageIds.length+' Bausteinen sichtbar';
 document.getElementById('archStageStatus').textContent=note?status+' · '+note:status;
}
function applyArchStageChange(note=''){
 const active=document.getElementById('panel').classList.contains('archActive');
 const anchor=active?architectureBlock:null;
 const old=anchor&&archView('map');
 const before=old?{x:old.cx+old.c.x,y:old.cy+old.c.y,scale:old.scale*old.c.z}:null;
 updateArchStageControls(note);
 if(active)renderArchitecture();
 if(before&&architectureBlock===anchor){
  const now=archView('map');
  if(now){Object.assign(now.c,{x:before.x-now.cx,y:before.y-now.cy,z:before.scale/now.scale});resizeArchitecture()}
 }
}
function adjacentArchStage(index,offset){
 if(index<0||index>=archStagePresets.length)return null;
 return archStagePresets[index+offset]||null;
}
function selectArchStage(id){
 const preset=archStagePresets.find(p=>p.id===id);if(!preset)return;
 archStageState.base=id;archStageState.modules=new Set(preset.ids);
 // Remember default-visible alternatives also for currently inactive modules.
 archStageState.choices=new Set(archStageChoices.filter(c=>!archStageHas(c.split('-')[0])||preset.visible_choices.includes(c)));
 applyArchStageChange();
}
function initArchStageControls(){
 const panel=document.getElementById('archStageControls'),picker=document.getElementById('archStageSelect');
 picker.innerHTML=archStagePresets.map(p=>'<option value="'+esc(p.id)+'">'+esc(archStagePresetLabel(p))+'</option>').join('')+
  '<option value="custom" disabled hidden>Eigene Auswahl</option>';
 const sizer=document.createElement('span');
 sizer.className='archStageSizer';sizer.setAttribute('aria-hidden','true');
 for(const label of [...archStagePresets.map(archStagePresetLabel),'Eigene Auswahl · Gesamtansicht']){
  const span=document.createElement('span');span.textContent=label;sizer.append(span);
 }
 picker.parentElement.append(sizer);
 $('#archSignalFamilies').insertAdjacentHTML('beforeend',Object.entries(ARCH.signals).map(([family,signal])=>'<span><svg class="archSignalLineSample" viewBox="0 0 28 12" aria-hidden="true" focusable="false"><path d="M1 6H21" fill="none" stroke="var(--arch-signal-'+family+')" stroke-width="2"/><path d="M20 2L27 6l-7 4Z" fill="var(--arch-signal-'+family+')"/></svg>'+esc(signal.name)+'</span>').join(''));
 const groups=document.getElementById('archModuleGroups');
 groups.innerHTML=archStageConfig.groups.map((group,i)=>{
  const opt=archStageGroupOptions(group),title=esc(group.title);
  const header=opt.length>1
   ?'<label class="archStageGroupToggle"><input type="checkbox" data-stage-group="section'+i+'" aria-label="'+title+': alle Optionen"><span>'+title+'</span></label>'
   :'<span>'+title+'</span>';
  return '<fieldset class="archStageGroup"><legend>'+header+'</legend>'+group.ids.map(archStageToggleMarkup).join('')+'</fieldset>';
 }).join('');
 picker.addEventListener('change',()=>selectArchStage(picker.value));
 for(const [button,offset] of [['archStagePrev',-1],['archStageNext',1]]){
  document.getElementById(button).addEventListener('click',()=>{
   const i=archStagePresets.findIndex(p=>p.id===archStageState.base);
   const stage=adjacentArchStage(i,offset);
   if(stage)selectArchStage(stage.id);
  });
 }
 const toggle=document.getElementById('archModulesToggle'),editor=document.getElementById('archModulesPanel');
 function openEditor(open){
  toggle.setAttribute('aria-expanded',String(open));editor.hidden=!open;
  requestAnimationFrame(()=>{sizeMapWindow();resizeArchitecture()});
 }
 toggle.addEventListener('click',()=>openEditor(editor.hidden));
 panel.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&!editor.hidden){
   e.stopPropagation();e.preventDefault();openEditor(false);toggle.focus();
  }
 });
 groups.addEventListener('change',e=>{
  const t=e.target;if(!(t instanceof HTMLInputElement))return;
  const altered=new Set(),requested=new Set();
  if(t.hasAttribute('data-stage-group')){
   const group=archStageConfig.groups[Number(t.dataset.stageGroup.replace('section',''))];
   for(const id of archStageGroupOptions(group))requested.add(id);
   for(const id of requested)archStageSetModule(id,t.checked,altered);
   if(t.checked)for(const c of archStageGroupChoices(group))archStageState.choices.add(c);
  }else if(t.hasAttribute('data-stage-module')){
   requested.add(t.dataset.stageModule);archStageSetModule(t.dataset.stageModule,t.checked,altered);
  }else if(t.hasAttribute('data-stage-choice')){
   const choice=t.dataset.stageChoice;if(!archSemanticChoiceAvailable(choice))return;
   if(t.checked)archStageState.choices.add(choice);else archStageState.choices.delete(choice);
  }else return;
  const other=[...altered].filter(id=>!requested.has(id));
  const note=other.length?(t.checked?'Mit eingeblendet: ':'Mit ausgeblendet: ')+other.map(id=>archSemanticLabel(id)).join(', '):'';
  applyArchStageChange(note);
 });
 updateArchStageControls();
 if(typeof ResizeObserver!=='undefined'){
  let frame=0;
  new ResizeObserver(()=>{
   cancelAnimationFrame(frame);
   if(panel.offsetHeight)frame=requestAnimationFrame(()=>{sizeMapWindow();resizeArchitecture()});
  }).observe(panel);
 }
}

const architectureSections=Object.fromEntries(archSections.map((_,i)=>['section'+i,true]));
const archRoleNames={core:'Umsetzungsvorlagen',other:'Weitere Literatur'};
const archPaperRoles=new Set(Object.keys(archRoleNames));
let shownCore=new Map();
let networkCarry=null,archCarryNode=null;

function architectureRoleMarkup(){
 return '<div id="archPaperRoles" role="group" aria-label="Rolle im Baustein"><strong>Rolle im Baustein</strong><div class="legendOptions">'+
 Object.entries(archRoleNames).map(([key,label])=>'<button type="button" class="legendToggle archRoleToggle" data-arch-role="'+key+'" aria-pressed="true"><i aria-hidden="true" class="roleDot '+key+'"></i><span>'+label+'</span></button>').join('')+'</div></div>';
}
function stageScopesForBlock(key){
 const choices=archVariants[key]||[];
 return choices.map((_,i)=>key+'-'+i).filter(archStageChoiceHas);
}
function stageBlockPapers(key){
 const block=archModules[key];
 if(!block||!archStageHas(key))return [];
 const variants=archVariants[key]||[],active=stageScopesForBlock(key);
 if(variants.length===active.length)return block.works;
 const assigned=new Set(variants.flatMap(v=>v[2]));
 const visible=new Set(active.flatMap(choice=>variants[Number(choice.split('-')[1])][2]));
 return block.works.filter(id=>!assigned.has(id)||visible.has(id));
}
function stageScopeHas(key){
 if(!key)return false;
 return architectureSections[key]?archStagePartHas(key):!!archModules[key]&&archStageHas(key);
}
let stagePaperIndexSignature=null,stagePaperIndex=new Map();
function stagePaperAssignments(){
 const signature=stageDiagramKey();
 if(stagePaperIndexSignature!==signature){
  stagePaperIndex=new Map();
  for(const key of archStageIds){
   for(const id of stageBlockPapers(key)){
    const keys=stagePaperIndex.get(id)||[];keys.push(key);stagePaperIndex.set(id,keys);
   }
  }
  stagePaperIndexSignature=signature;
 }
 return stagePaperIndex;
}
function stageKeysForPaper(id){
 return stagePaperAssignments().get(id)||[];
}
function scopedBlock(key,choice){
 if(!stageScopeHas(key))return {name:'',purpose:'',papers:[]};
 if(architectureSections[key]){
  const part=archSections[Number(key.slice(7))];
  return {name:archSemanticSectionTitle(key),purpose:'',papers:[...new Set(part.modules.flatMap(stageBlockPapers))]};
 }
 const block=archModules[key],papers=stageBlockPapers(key);
 if(!choice)return {name:archSemanticLabel(key,block.name),purpose:archSemanticDescription(key),papers};
 if(!archStageChoiceHas(choice))return {name:'',purpose:'',papers:[]};
 const variant=archVariants[key][Number(choice.split('-')[1])],allowed=new Set(variant[2]);
 return {name:variant[1],purpose:archDoc.project[choice]||archSemanticDescription(key),papers:papers.filter(id=>allowed.has(id))};
}
function basisForScope(key,choice){
 const basis=new Map();
 if(!stageScopeHas(key)||choice&&!archStageChoiceHas(choice))return basis;
 const keys=architectureSections[key]?archSections[Number(key.slice(7))].modules.filter(archStageHas):[key];
 for(const block of keys){
  const allowed=new Set(scopedBlock(block,choice).papers);
  const visible=stageScopesForBlock(block);
  const changed=visible.length!==(archVariants[block]||[]).length;
  const scopes=choice?[choice]:changed?[block,...visible]:[block];
  for(const scope of scopes)for(const [id,reason] of Object.entries(archDoc.basis[scope]||{})){
   if(!allowed.has(id))continue;
   const reasons=basis.get(id)||[],description=keys.length>1?archSemanticLabel(block)+' · '+reason:reason;
   if(!reasons.includes(description))reasons.push(description);
   basis.set(id,reasons);
  }
 }
 return basis;
}
function blockCard(key,choice,architecture){
 const scope=scopedBlock(key,choice),basis=basisForScope(key,choice);
 const project=archSemanticProject(key,choice);
 const setup=archSemanticGuidance(key);
 const settings=setup?'<dl class="moduleSetup"><dt>Rolle</dt><dd>'+esc(setup[0])+'</dd><dt>Eingang und Abhängigkeit</dt><dd>'+esc(setup[1])+'</dd><dt>Konfiguration und Prüfung</dt><dd>'+esc(setup[2])+'</dd></dl>':'';
 const sections=architectureSections[key]?archSections[Number(key.slice(7))].modules.filter(archStageHas).map(id=>archSemanticLabel(id)).join(' · '):'';
 const entries=[...basis].sort(([a],[b])=>orderPapers(a,b)).map(([id,reasons])=>'<li>'+nodeButton(id)+'<br>'+esc(reasons.join(' '))+'</li>');
 return '<section class="infobox"><h2>'+esc(scope.name)+'</h2><p>'+esc(scope.purpose||sections)+'</p>'+
  settings+(project&&project!==scope.purpose?'<p>'+esc(project)+'</p>':'')+(entries.length?'<h3>'+esc(archModules[key]?.basis_title||'Umsetzungsvorlagen')+'</h3><ul>'+entries.join('')+'</ul>':'')+
  (architecture?'':'<button type="button" data-carry-back>In der Architektur anzeigen</button>')+'</section>';
}
function syncSelectionBadge(architecture){
 const badge=$('#archCarry');
 const text=architecture?archCarryNode?longName(archCarryNode):'':networkCarry?scopedBlock(networkCarry.key,networkCarry.choice).name:'';
 badge.hidden=!text;
 if(text)badge.textContent='Ausgewählt · '+text;
}

const archTypes={'extends':'Baut auf','compares':'Vergleicht mit','cites':'Verweist auf'};
const archCameras={map:{x:0,y:0,z:1}};
const archFrame=[0,0,1255,655];
function archMarker(name,color){
 return '<marker id="'+name+'" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0L8 4L0 8z" fill="'+color+'"/></marker>';
}
let stageDiagramParts=[];
function stageDiagramPortrait(){return window.innerWidth<840}
function stageArchReadingHeight(){
 if(!stageDiagramPortrait())return Math.min(620,Math.max(420,window.innerHeight*.65));
 const visual=document.getElementById('visual');
 // In portrait, keep the map in the page's native vertical scroll. This fits
 // the active diagram to its width instead of shrinking all chips into a square.
 return Math.max(460,Math.min(1.25,(visual.clientWidth-5)/Math.max(1,archFrame[2]))*archFrame[3]+3);
}
function stageDiagramKey(){
 return (stageDiagramPortrait()?'p':'w')+archSections.flatMap(g=>g.modules.map(id=>archStageHas(id)?[id,...stageScopesForBlock(id)].join('.'):'')).join('|');
}
function diagramBlock([key,label,x,y,w]){
 return '<g class="component '+(archStageCore.has(key)?'':'extra')+'" transform="translate('+x+' '+y+')" data-block="'+esc(key)+'" role="button" tabindex="0" aria-label="'+esc(label+' · Literatur anzeigen')+'" aria-controls="archBoard"><title>'+esc(label+' · '+(archSemanticDescription(key)||archModules[key].purpose))+'</title><rect width="'+w+'" height="28" rx="5"/><text x="'+w/2+'" y="18.5">'+esc(label)+'</text></g>';
}
function stageFlowAttr(a,b){
 return ' data-flow="'+esc(a+'-'+b)+'" data-flow-from="'+esc(a)+'" data-flow-to="'+esc(b)+'"';
}
// The arrows inside a section; a gutter arrow runs along the section's left edge, clear of the method choices.
function stageInnerArrows(g){
 return (g.arrows||[]).map(arrow=>{
  const p=g.items.find(r=>r[0]===arrow.from),q=g.items.find(r=>r[0]===arrow.to);
  if(!p||!q)return '';
  const d=arrow.gutter?'M'+p[2]+' '+(p[3]+14)+'H5V'+(q[3]+14)+'H'+(q[2]-2)
   :p[3]===q[3]?'M'+(p[2]+p[4]+1)+' '+(p[3]+14)+'H'+(q[2]-2):'M'+(p[2]+p[4])+' '+(p[3]+18)+'H'+(g.w-4)+'V'+(q[3]+10)+'H'+(q[2]+q[4]+1);
  return '<path class="innerArrow"'+(arrow.label?' aria-label="'+esc(arrow.label)+'"':'')+stageFlowAttr(arrow.from,arrow.to)+' d="'+d+'" marker-end="url(#flowExtra)"><title>'+esc(arrow.title)+'</title></path>';
 }).join('');
}
// The routes whose sections and modules show and whose condition holds, in the project's order.
function stageRoutes(){
 return archDoc.routes.filter(r=>stageDiagramParts[r.from]&&stageDiagramParts[r.to]&&archStageHas(r.source)&&archStageHas(r.target)&&archWhen(r.when)).map(r=>({...r,a:r.from,b:r.to}));
}
function stageClean(line){
 const pts=[];
 for(const p of line){
  const q=pts[pts.length-1];if(q&&p[0]===q[0]&&p[1]===q[1])continue;
  const r=pts[pts.length-2];
  if(r&&((r[0]===q[0]&&q[0]===p[0])||(r[1]===q[1]&&q[1]===p[1])))pts.pop();
  pts.push(p);
 }
 return pts;
}
function stageSegmentHit(p,q,r,pad=0){
 const l=r.x-pad,h=r.x+r.w+pad,t=r.y-pad,b=r.y+r.h+pad;
 if(p[0]===q[0])return p[0]>l&&p[0]<h&&Math.max(p[1],q[1])>t&&Math.min(p[1],q[1])<b;
 return p[1]>t&&p[1]<b&&Math.max(p[0],q[0])>l&&Math.min(p[0],q[0])<h;
}
function stageOrthPath(pts){return pts.map((p,i)=>i?(p[0]===pts[i-1][0]?'V'+p[1]:'H'+p[0]):'M'+p[0]+' '+p[1]).join('')}
function stageChannelPath(start,end,groups,xs,ys){
 const axis=(a,base)=>[...new Set([...base,start[a],end[a]])].sort((x,y)=>x-y);
 const xx=axis(0,xs),yy=axis(1,ys),nx=xx.length,ny=yy.length;
 const key=(x,y)=>x+y*nx;
 const src=key(xx.indexOf(start[0]),yy.indexOf(start[1])),dst=key(xx.indexOf(end[0]),yy.indexOf(end[1]));
 const previous=new Int32Array(nx*ny).fill(-1),queue=[src];previous[src]=src;
 for(let n=0;n<queue.length&&previous[dst]<0;n++){
  const at=queue[n],x=at%nx,y=Math.floor(at/nx);
  for(const [i,j] of [[x-1,y],[x+1,y],[x,y-1],[x,y+1]]){
   if(i<0||j<0||i>=nx||j>=ny||previous[key(i,j)]!==-1)continue;
   if(groups.some(g=>stageSegmentHit([xx[x],yy[y]],[xx[i],yy[j]],g,2)))continue;
   previous[key(i,j)]=at;queue.push(key(i,j));
  }
 }
 if(previous[dst]<0)return null;
 const path=[];
 for(let at=dst;;at=previous[at]){path.push([xx[at%nx],yy[Math.floor(at/nx)]]);if(at===src)break}
 return stageClean(path.reverse());
}
// The two measured master drawings reserve every group, component, choice and
// data channel. A stage selects elements from the master without moving them.
function fixedArchChoice([id,x,y,width]){
 if(!archStageChoiceHas(id))return '';
 const [key,index]=id.split('-'),[name,detail]=archVariants[key][Number(index)];
 return '<g class="variant" data-choice="'+esc(id)+'" role="button" tabindex="0" aria-controls="archBoard" aria-label="'+esc(detail+' · Literatur anzeigen')+'" transform="translate('+x+' '+y+')"><title>'+esc(detail)+'</title><rect width="'+width+'" height="23" rx="9"/><text x="'+width/2+'" y="15.5">'+esc(name)+'</text></g>';
}
function fixedArchSection(slot){
 const section=archSections[slot.i];
 const items=slot.items.filter(([id])=>archStageHas(id)).map(([id,x,y,w])=>[id,archSemanticLabel(id),x,y,w]);
 if(!items.length)return null;
 return {...section,...slot,items,title:archSemanticSectionTitle(slot.i)};
}
function fixedArchWirePath(edge,template){
 const base=template.paths[edge.a+'-'+edge.b];
 // For interchangeable signals between the same two sections, reserve a
 // distinct port on the receiver's side and retain the same shared corridor.
 const offset=edge.offset||0;
 let pts=base;
 if(offset){
  const end=base.at(-1),before=base.at(-2),axis=end[0]===before[0]?1:0,across=1-axis;
  const sign=Math.sign(end[axis]-before[axis]),len=Math.abs(end[axis]-before[axis]);
  const stub=Math.min(4,len/2),near=end.slice(),shifted=end.slice();
  near[axis]-=stub*sign;shifted[across]+=offset;
  const corner=near.slice();corner[across]+=offset;
  pts=[...base.slice(0,-1),near,corner,shifted];
 }
 if(!edge.underpass)return stageOrthPath(stageClean(pts));
 // An underpass separates this route from an independent signal at the same
 // crossing. Its fixed gap preserves the route in every custom selection.
 const [cx,cy]=template.underpass;
 let path='M'+pts[0][0]+' '+pts[0][1];
 for(let i=1;i<pts.length;i++){
  const a=pts[i-1],b=pts[i],axis=a[1]===b[1]?0:1,v=axis===0?cx:cy;
  if((axis===0?a[1]===cy:a[0]===cx)&&v>Math.min(a[axis],b[axis])&&v<Math.max(a[axis],b[axis])){
   const r=Math.min(4,Math.abs(b[axis]-a[axis])/3),sgn=Math.sign(b[axis]-a[axis]);
   const l=v-r*sgn,h=v+r*sgn;
   path+=axis===0?'H'+l+'M'+h+' '+cy:'V'+l+'M'+cx+' '+h;
  }
  path+=(axis===0?'H'+b[0]:'V'+b[1]);
 }
 return path;
}
function fixedArchWires(template){
 const seen=[],labels=template.labels||{};
 return stageRoutes().map(edge=>{
  const id='section'+edge.a+'-section'+edge.b;
  const position=labels[edge.a+'-'+edge.b];
  if(edge.label&&position)seen.push('<text class="flowLabel" text-anchor="middle" pointer-events="none" data-label-for="'+id+'"'+(edge.signal?' data-signal-family="'+esc(edge.signal)+'"':'')+' x="'+position[0]+'" y="'+position[1]+'">'+esc(edge.label)+'</text>');
  return '<path class="flowLine '+(edge.main?'':'extra')+'"'+stageFlowAttr('section'+edge.a,'section'+edge.b)+' data-source-module="'+esc(edge.source)+'" data-target-module="'+esc(edge.target)+'" aria-label="'+esc(edge.title)+'" d="'+fixedArchWirePath(edge,template)+'" marker-end="url(#'+(edge.main?'flowMain':'flowExtra')+')"><title>'+esc(edge.title)+'</title></path>';
 }).join('')+seen.join('');
}
function architectureDiagram(){
 const template=archDoc.masters[stageDiagramPortrait()?'portrait':'desktop'];
 const marker=archMarker('flowMain','var(--graph-flow-main)')+archMarker('flowExtra','var(--graph-flow-extra)');
 archFrame.splice(0,4,...template.frame);
 stageDiagramParts=template.sections.map(fixedArchSection);
 const wires=fixedArchWires(template);
 const groups=stageDiagramParts.filter(Boolean).map(g=>'<g transform="translate('+g.x+' '+g.y+')" data-section="'+g.i+'" class="systemGroup '+(g.optional?'extra':'')+'"><g data-block="section'+g.i+'" role="button" tabindex="0" aria-label="'+esc(g.title+' · Literatur anzeigen')+'" aria-controls="archBoard"><rect class="systemBox" pointer-events="none" width="'+g.w+'" height="'+g.h+'" rx="9"/><text class="systemTitle" x="12" y="22">'+esc(g.title)+'</text></g>'+stageInnerArrows(g)+g.items.map(diagramBlock).join('')+g.variants.map(fixedArchChoice).join('')+'</g>').join('');
 const empty=groups?'':'<text class="flowLabel" x="'+archFrame[2]/2+'" y="'+archFrame[3]/2+'">Keine Architekturbausteine eingeblendet.</text>';
 return '<svg class="archCanvas" data-surface="map" data-bounds="'+archFrame.join(' ')+'" viewBox="'+archFrame.join(' ')+'" tabindex="0" role="group" aria-label="Zusammenarbeit der Architekturbausteine"><defs>'+marker+'</defs>'+wires+groups+empty+'</svg>';
}

function architectureMatches(id){
 return !!originalWorks[id]&&paperFits(id)&&S.nodeKinds.has(paperStatus(id));
}

const archMeasure=document.createElement('canvas').getContext('2d');
archMeasure.font='12px Arial';
function archLines(text,maxWidth){
 const lines=[];
 let line='';
 for(const word of text.split(/\s+/)){
  if(line&&archMeasure.measureText(line+' '+word).width>maxWidth){lines.push(line);line=word}
  else line=line?line+' '+word:word;
 }
 if(line)lines.push(line);
 return lines;
}
function selectedArchGeometry(svg){
 const key=activeVariant?'data-choice':'data-block';
 const value=activeVariant||architectureBlock;
 const active=[...svg.querySelectorAll('['+key+']')].find(el=>el.getAttribute(key)===value);
 for(const el of svg.querySelectorAll('[data-block],[data-choice]')){
  el.setAttribute('aria-pressed',String(el===active));
 }
 if(!active)return null;
 const section=active.closest('.systemGroup'),group=stageDiagramParts[Number(section.dataset.section)];
 const rect=active.querySelector('rect').getBBox(),matrix=active.transform.baseVal.consolidate()?.matrix;
 const x=group.x+(matrix?.e||0)+rect.x,y=group.y+(matrix?.f||0)+rect.y;
 const cx=x+rect.width/2,cy=y+rect.height/2;
 const sectionY=group.y+group.h/2;
 const side=sectionY<archFrame[3]*.32?'top':sectionY>archFrame[3]*.68?'bottom':cx<archFrame[2]/2?'left':'right';
 return {side,cx,cy,group,x,y,w:rect.width,h:rect.height};
}

function edgePaperLayout(members,anchor,span,width,height){
 const horizontal=anchor.side==='top'||anchor.side==='bottom';
 const positive=anchor.side==='bottom'||anchor.side==='right';
 const sign=positive?1:-1;
 const edge=positive?(horizontal?height:width):0;
 const center=horizontal?anchor.cx:anchor.cy;
 const offset=((horizontal?width:height)-span)/2;
 const nodes=[],rails=[];
 let depth=20;
 const lanesByTier=[true,false].flatMap(basis=>[...tierDefinitions,undefined].map(tier=>members.filter(n=>n.basis===basis&&n.tier===tier)));
 for(const matches of lanesByTier){
  if(!matches.length)continue;
  const lanes=[];let lane=[],used=0;
  for(const member of matches){
   const node={...member};
   const size=horizontal?node.w:node.h;
   const gap=horizontal?13:5;
   if(lane.length&&used+gap+size>span-34){lanes.push(lane);lane=[];used=0}
   lane.push(node);used+=(lane.length>1?gap:0)+size;
  }
  if(lane.length)lanes.push(lane);
  for(const lane of lanes){
   const along=n=>horizontal?n.w:n.h,across=n=>horizontal?n.h:n.w;
   const gap=horizontal?13:5;
   const extent=lane.reduce((v,n)=>v+along(n),0)+(lane.length-1)*gap;
   const thickness=Math.max(...lane.map(across));
   let cursor=Math.max(offset+13,Math.min(offset+span-13-extent,center-extent/2));
   const startRail=edge+sign*depth;
   const points=[];
   for(const n of lane){
    if(horizontal){
     n.left=cursor;n.top=positive?startRail+5:startRail-5-thickness;
     n.x=n.left+10;n.y=n.top+thickness/2;
     n.textX=n.x+16;n.align='start';
     points.push([n.x,startRail,n.x,n.y-sign*10]);
    }else{
     n.top=cursor;n.y=n.top+n.h/2;n.x=startRail+sign*15;
     n.left=positive?n.x-10:n.x+10-n.w;
     n.textX=n.x+sign*16;n.align=positive?'start':'end';
     points.push([startRail,n.y,n.x-sign*10,n.y]);
    }
    n.midY=n.y;n.radius=depth;
    cursor+=along(n)+gap;nodes.push(n);
   }
   const first=points[0],last=points[points.length-1];
   if(points.length>1)rails.push('M'+first[0]+' '+first[1]+'L'+last[0]+' '+last[1]);
   for(const [x1,y1,x2,y2] of points)rails.push('M'+x1+' '+y1+'L'+x2+' '+y2);
   depth+=thickness+10;
  }
  depth+=5;
 }
 return {nodes,rails,horizontal,sign,edge};
}

function fitPaperLanes(ids,anchor,viewport){
 const horizontal=anchor.side==='top'||anchor.side==='bottom';
 const scale=horizontal?1.55:1.22;
 const width=archFrame[2]/scale,height=archFrame[3]/scale;
 const start=horizontal?width:height;
 const members=ids.slice().sort(orderPapers).map(id=>{
  const lines=archLines(D.paperLabels[id].title,155);
  const textWidth=Math.max(...lines.map(line=>archMeasure.measureText(line).width));
  return {id,basis:shownCore.has(id),tier:tierDefinitions.find(t=>t.code===D.paperTiers[id]),lines,year:String(originalWorks[id].year||'o. J.'),w:Math.max(textWidth,24)+32,h:lines.length*14+17};
 });
 const point={...anchor,cx:anchor.cx/scale,cy:anchor.cy/scale};
 let best,score=-1;
 for(const ratio of [.75,1,1.22,1.5,1.85,2.25,2.8,3.4,4.2,5.2]){
  const layout=edgePaperLayout(members,point,start*ratio,width,height);
  let left=0,right=width,top=0,bottom=height;
  for(const n of layout.nodes){
   left=Math.min(left,n.left-12);right=Math.max(right,n.left+n.w+12);
   top=Math.min(top,n.midY-n.h/2-12);bottom=Math.max(bottom,n.midY+n.h/2+12);
  }
  const fit=Math.min(viewport.width/(right-left),viewport.height/(bottom-top));
  if(fit>score+.0001){score=fit;best=layout}
 }
 return {...best,scale};
}

function drawEdgePapers(svg,anchor,ids,edges){
 let layer=svg.querySelector('#archBoard');
 if(layer)layer.remove();
 svg.dataset.bounds=archFrame.join(' ');
 if(!anchor)return;
 const {nodes,rails,horizontal,sign,edge,scale}=fitPaperLanes(ids,anchor,svg.getBoundingClientRect());
 const {group,side}=anchor,cx=anchor.cx/scale,cy=anchor.cy/scale;
 const exitX=horizontal?cx:(sign<0?group.x:group.x+group.w)/scale;
 const exitY=horizontal?(sign<0?group.y:group.y+group.h)/scale:cy;
 const start=[exitX*scale,exitY*scale],padding=8;
 const movement=horizontal?[0,sign]:[sign,0],entry=[start[0]+movement[0]*padding,start[1]+movement[1]*padding];
 const outside=(edge+sign*20)*scale,target=horizontal?[start[0],outside]:[outside,start[1]];
 const sections=stageDiagramParts.filter(Boolean);
 const obstacles=[...sections,...Array.from(svg.querySelectorAll('.flowLabel'),label=>{const b=label.getBBox();return {x:b.x,y:b.y,w:b.width,h:b.height}})];
 const xs=sections.flatMap(g=>[g.x-9,g.x+g.w+9]),ys=sections.flatMap(g=>[g.y-9,g.y+g.h+9]);
 const walk=stageChannelPath(entry,target,obstacles,xs,ys)||stageChannelPath(entry,target,sections,xs,ys);
 let lead=stageOrthPath(stageClean([start,...(walk||[entry,target])]).map(p=>p.map(v=>v/scale)));
 const nearest=nodes.filter(n=>n.radius===nodes[0]?.radius);
 if(nearest.length){
  const across=nearest.map(n=>horizontal?n.x:n.y);
  const from=horizontal?cx:cy;
  const target=Math.max(Math.min(...across),Math.min(from,Math.max(...across)));
  lead+=(horizontal?'H':'V')+target;
 }
 const marks=nodes.map(n=>{
  const label=D.paperLabels[n.id].title,code=n.tier?.code||'';
  const palette=statusInfo[paperStatus(n.id)];
  const yearTier=S.paperColorMode==='year'&&n.tier?.index<2; // the first two tiers keep their ring under the year colours
  const line0=n.midY-(n.lines.length-1)*7-2;
  const hitY=n.midY-n.h/2;
  return '<g class="archPublication" role="button" tabindex="0" data-basis="'+n.basis+'" data-arch-paper="'+esc(n.id)+'" data-tier="'+esc(code)+'" data-radius="'+n.radius+'" aria-pressed="'+(openPublication===n.id)+'" aria-label="'+esc(label+' · '+n.year+' · '+code+(n.basis?' · Umsetzungsvorlage':''))+'"><title>'+esc(originalWorks[n.id].title+(n.basis?' · Umsetzungsvorlage: '+shownCore.get(n.id).join(' '):''))+'</title><rect class="hitArea" x="'+(n.left-1)+'" y="'+hitY+'" width="'+(n.w+2)+'" height="'+n.h+'"/>'+(n.basis?'<circle class="basisRing" cx="'+n.x+'" cy="'+n.y+'" r="11.5"/>':'')+'<circle class="paperDot" '+(['var(--graph-tier-0-fill)','var(--graph-year-4-fill)','var(--graph-year-5-fill)'].includes(palette.fill)?'data-light-glyph ':'')+'cx="'+n.x+'" cy="'+n.y+'" r="9" fill="'+palette.fill+'"'+paleDisc(n.id,palette.fill)+' stroke="'+(yearTier?n.tier.stroke:palette.stroke)+'"'+(yearTier&&n.tier.index===1?' stroke-dasharray="3 2"':'')+'/><text class="edgeTier"'+(n.tier&&lacksPdf(n.id)?' style="fill:'+n.tier.ink+'"':'')+' x="'+n.x+'" y="'+(n.y+3)+'">'+esc(code)+'</text><text class="edgePaperName" style="text-anchor:'+n.align+'">'+n.lines.map((s,j)=>'<tspan x="'+n.textX+'" y="'+(line0+j*14)+'">'+esc(s)+'</tspan>').join('')+'<tspan class="edgePaperYear" x="'+n.textX+'" y="'+(line0+(n.lines.length-1)*14+12)+'">'+esc(n.year)+'</tspan></text></g>';
 }).join('');
 const ns='http://www.w3.org/2000/svg';
 layer=document.createElementNS(ns,'g');layer.id='archBoard';layer.dataset.side=side;layer.setAttribute('transform','scale('+scale+')');
 layer.setAttribute('role','group');layer.setAttribute('aria-label','Zugeordnete Publikationen');layer.setAttribute('tabindex','-1');
 const clipX=side==='right'?edge:Math.min(-1,...nodes.map(n=>n.left-100));
 const clipY=side==='bottom'?edge:Math.min(-1,...nodes.map(n=>n.midY-n.h/2-100));
 const clipRight=side==='left'?edge:Math.max(archFrame[2],...nodes.map(n=>n.left+n.w+100));
 const clipBottom=side==='top'?edge:Math.max(archFrame[3],...nodes.map(n=>n.midY+n.h/2+100));
 const clip='<clipPath id="archEdgeClip"><rect x="'+clipX+'" y="'+clipY+'" width="'+(clipRight-clipX)+'" height="'+(clipBottom-clipY)+'"/></clipPath>';
 layer.innerHTML='<defs>'+clip+archRelations.map(t=>archMarker('arch-'+t,kind[t].c)).join('')+'</defs><path class="edgeLeader" d="'+lead+'"/><path class="edgeRails" d="'+rails.join(' ')+'"/><g clip-path="url(#archEdgeClip)">'+drawPaperRelations(nodes,edges)+'</g>'+marks;
 if(!nodes.length){
  const label=document.createElementNS(ns,'text');
  label.setAttribute('x',horizontal?cx:edge+sign*25);
  label.setAttribute('y',horizontal?edge+sign*36:cy+4);
  label.setAttribute('text-anchor',horizontal?'middle':sign>0?'start':'end');
  label.setAttribute('class','emptyPapers');
  label.textContent='Keine Literatur für diese Filter';layer.append(label);
 }
 svg.append(layer);
 const fitElements=nodes.length?Array.from(layer.querySelectorAll('.archPublication,.edgeLeader,.edgeRails')):Array.from(layer.querySelectorAll('.emptyPapers,.edgeLeader'));
 const boxes=fitElements.map(el=>el.getBBox()),pad=12;
 const xmin=Math.min(...boxes.map(b=>b.x)),ymin=Math.min(...boxes.map(b=>b.y));
 const xmax=Math.max(...boxes.map(b=>b.x+b.width)),ymax=Math.max(...boxes.map(b=>b.y+b.height));
 const b={x:xmin*scale,y:ymin*scale,width:(xmax-xmin)*scale,height:(ymax-ymin)*scale};
 const x=Math.min(0,b.x-pad),y=Math.min(0,b.y-pad);
 svg.dataset.bounds=[x,y,Math.max(archFrame[2],b.x+b.width+pad)-x,Math.max(archFrame[3],b.y+b.height+pad)-y].join(' ');
}

let archEvidence=new Map();
function paperRelations(ids){
 const active=new Set(ids),edges=[];
 for(const pair of literaturePairs.values()){
  const base=pair.base||pair.transfers[0];
  if(!active.has(base.a)||!active.has(base.b))continue;
  const e=visiblePaperRelation(pair,archEdgeSelection);if(e)edges.push(e);
 }
 return edges;
}
function drawPaperRelations(nodes,edges){
 const byId=new Map(nodes.map(n=>[n.id,n]));
 return edges.map(e=>{
  const a=byId.get(e.a),b=byId.get(e.b);
  const dx=b.x-a.x,dy=b.y-a.y,len=Math.hypot(dx,dy);
  if(!len)return '';
  const nx=-dy/len,ny=dx/len,mx=(a.x+b.x)/2,my=(a.y+b.y)/2;
  let bend=Math.min(72,13+.14*len);
  if(Math.hypot(mx,my)<90)bend+=70;
  if(mx*nx+my*ny<0&&Math.hypot(mx,my)>1)bend=-bend;
  // Opposite directions follow separate curves when both relationships are documented.
  if(edges.some(other=>other.a===e.b&&other.b===e.a))bend=Math.abs(bend);
  const cx=mx+nx*bend,cy=my+ny*bend,la=Math.hypot(cx-a.x,cy-a.y),lb=Math.hypot(cx-b.x,cy-b.y);
  const path='M'+(a.x+7*(cx-a.x)/la)+' '+(a.y+7*(cy-a.y)/la)+' Q'+cx+' '+cy+' '+(b.x+9*(cx-b.x)/lb)+' '+(b.y+9*(cy-b.y)/lb);
  const title=D.paperLabels[e.a].title+' '+edgePhrase(e)+' '+D.paperLabels[e.b].title;
  return '<g class="archRelation" tabindex="0" role="button" data-relation="'+esc(e.id)+'" aria-label="'+esc(title)+'"><title>'+esc(title)+'</title><path class="archRelationStroke" d="'+path+'" stroke="'+kind[e.t].c+'" '+(kind[e.t].d?'stroke-dasharray="'+kind[e.t].d+'" ':'')+'marker-end="url(#arch-'+e.t+')"/><path class="archRelationHit" d="'+path+'"/></g>';
 }).join('');
}
function updateArchInfo(){
 updateDetail();
 for(const el of archRoot.querySelectorAll('[data-arch-paper]'))el.setAttribute('aria-pressed',String(el.dataset.archPaper===openPublication));
 for(const el of archRoot.querySelectorAll('[data-relation]')){
  const e=archEvidence.get(el.dataset.relation);
  el.setAttribute('aria-pressed',String(e.id===openArchEdge));
  el.classList.toggle('related',!!openPublication&&(e.a===openPublication||e.b===openPublication));
  el.classList.toggle('faded',!!openPublication&&e.a!==openPublication&&e.b!==openPublication);
 }
}

function markStageAdditions(scene){
 const presetId=document.getElementById('archStageControls').dataset.preset;
 if(scene.dataset.markedStage===presetId)return;
 scene.dataset.markedStage=presetId;
 for(const item of scene.querySelectorAll('[data-stage-added]')){
  item.removeAttribute('data-stage-added');
  item.removeAttribute('aria-description');
  item.querySelector('.stageNewBadge')?.remove();
 }
 const stage=archStagePresets.find(preset=>preset.id===presetId);
 if(!stage)return;
 const modules=new Set(stage.added||[]);
 const variants=new Set((stage.added_choices||[]).filter(id=>!modules.has(id.split('-')[0])));
 const last=archStageConfig.stages.at(-1).id;
 for(const item of scene.querySelectorAll('.component[data-block],.variant[data-choice]')){
  if(!modules.has(item.dataset.block)&&!variants.has(item.dataset.choice))continue;
  item.setAttribute('data-stage-added','');
  item.setAttribute('aria-description',stage.id==='all'?'Zusätzlich gegenüber '+last:'Neu in '+stage.id);
  const width=item.querySelector('rect').width.baseVal.value;
  const x=Math.max(1,width-28);
  item.insertAdjacentHTML('beforeend','<g class="stageNewBadge" transform="translate('+x+' -4)" aria-hidden="true" pointer-events="none"><rect width="24" height="10" rx="3"/><text x="12" y="7.6">NEU</text></g>');
 }
 for(const group of scene.querySelectorAll('.systemGroup')){
  const items=[...group.querySelectorAll('.component')];
  if(!items.length||!items.every(item=>modules.has(item.dataset.block)))continue;
  const badge=items[0].querySelector('.stageNewBadge');
  if(!badge)continue;
  const head=group.querySelector('[data-block^="section"]');
  head.append(badge);badge.setAttribute('transform','translate('+(head.querySelector('rect').width.baseVal.value-35)+' -4)');
  head.setAttribute('data-stage-added','');head.setAttribute('aria-description','Neu in dieser Stufe');
  for(const item of group.querySelectorAll('.component,.variant')){
   item.removeAttribute('data-stage-added');item.removeAttribute('aria-description');item.querySelector('.stageNewBadge')?.remove();
  }
 }
}

// The signal family and kind of a route or inner arrow by its modules `<source>-<target>`.
const archSignalOf=new Map([...(archDoc.routes||[]).map(r=>[r.source+'-'+r.target,r]),...archSections.flatMap(s=>(s.arrows||[]).map(a=>[a.from+'-'+a.to,a]))]);
function paintArchitectureSignals(svg){
 const ns='http://www.w3.org/2000/svg',defs=svg.querySelector('defs');
 const markers=document.createElementNS(ns,'g');
 markers.innerHTML=Object.keys(ARCH.signals).map(family=>archMarker('archSignalHead-'+family,'var(--arch-signal-'+family+')')).join('');
 defs.append(...markers.children);
 for(const path of svg.querySelectorAll('path.flowLine,path.innerArrow')){
  const from=path.dataset.sourceModule||path.dataset.flowFrom,to=path.dataset.targetModule||path.dataset.flowTo;
  const signal=archSignalOf.get(from+'-'+to),family=signal?.signal;
  if(!family)continue;
  const control=Boolean(signal.control);
  path.dataset.signalFamily=family;path.dataset.signalKind=control?'control':'data';
  path.setAttribute('marker-end','url(#archSignalHead-'+family+')');
  let title=path.querySelector('title');
  const original=path.getAttribute('aria-label')||title?.textContent||from+' → '+to;
  const label=original+' · '+ARCH.signals[family].name+' · '+(control?'Steuersignal':'Datenpfad');
  if(!title){title=document.createElementNS(ns,'title');path.prepend(title);}
  title.textContent=label;path.setAttribute('aria-label',label);path.setAttribute('role','img');
 }
 for(const [i,section] of archSections.entries()){
  const family=section.signal,glyphs=ARCH.signals[family]?.glyph;
  const header=svg.querySelector('[data-block="section'+i+'"]'),rect=header?.querySelector('.systemBox');
  if(!glyphs||!rect)continue;
  const glyph=document.createElementNS(ns,'svg'),size=13;
  glyph.setAttribute('x',Number(rect.getAttribute('width'))-size-6);glyph.setAttribute('y','10');
  glyph.setAttribute('width',size);glyph.setAttribute('height',size);glyph.setAttribute('viewBox','0 0 16 16');
  glyph.setAttribute('class','archGroupSignal');glyph.dataset.signalFamily=family;
  glyph.setAttribute('fill','none');glyph.setAttribute('stroke','currentColor');glyph.setAttribute('stroke-width','1.8');
  glyph.setAttribute('stroke-linecap','round');glyph.setAttribute('stroke-linejoin','round');
  glyph.setAttribute('aria-hidden','true');glyph.innerHTML=glyphs;header.append(glyph);
 }
}

function renderArchitecture(){
 if(architectureBlock&&!stageScopeHas(architectureBlock)){
  architectureBlock=null;activeVariant=null;openPublication=null;retainedArchPaper=null;openArchEdge=null;
 }else if(activeVariant&&!archStageChoiceHas(activeVariant)){
  activeVariant=null;openPublication=null;retainedArchPaper=null;openArchEdge=null;
 }
 const block=architectureBlock?scopedBlock(architectureBlock,activeVariant):null;
 const allIds=block?.papers||[];
 shownCore=basisForScope(architectureBlock,activeVariant);
 const matched=allIds.filter(architectureMatches);
 const ids=matched.filter(id=>archPaperRoles.has(shownCore.has(id)?'core':'other'));
 if(retainedArchPaper&&retainedArchPaper===openPublication&&allIds.includes(openPublication)&&!ids.includes(openPublication))ids.push(openPublication);
 if(block&&!ids.includes(openPublication))openPublication=null;
 if(openPublication!==retainedArchPaper||architectureMatches(retainedArchPaper))retainedArchPaper=null;
 const nav=$('#archPhases');
 const signature=stageDiagramKey();
 if(!nav.firstElementChild||nav.dataset.stageSignature!==signature){
  nav.innerHTML=architectureDiagram();paintArchitectureSignals(nav.firstElementChild);nav.dataset.stageSignature=signature;if(stageDiagramPortrait())sizeMapWindow();
  if($('#search').value.trim())search();
 }
 // The method cards of a module's chosen variants while the module is selected.
 const cards=$('#archCards'),card=ARCH.cards[architectureBlock],chosen=card?stageScopesForBlock(architectureBlock):[];
 cards.hidden=!chosen.length;
 cards.innerHTML=chosen.length?'<h3>'+esc(card.title)+'</h3><div class="resMethods" style="--active-methods:'+chosen.length+'">'+
  card.items.map(([name,text],i)=>'<div'+(chosen.includes(architectureBlock+'-'+i)?'':' hidden')+'><strong>'+esc(name)+'</strong><p>'+esc(text)+'</p></div>').join('')+'</div><p>'+esc(card.note)+'</p>':'';
 const edges=block&&archEdgeSelection.size?paperRelations(ids):[];
 archEvidence=new Map(edges.map(e=>[e.id,e]));
 if(!archEvidence.has(openArchEdge))openArchEdge=null;
 $('#archEdgeCount').textContent=block?edges.length+(edges.length===1?' sichtbare Verbindung':' sichtbare Verbindungen'):'';
 const scene=nav.firstElementChild;
 markStageAdditions(scene);
 const anchor=selectedArchGeometry(scene);
 drawEdgePapers(scene,anchor,ids,edges);
 updateArchInfo();resizeArchitecture();
}
function revealArchBlock(key,choice=null,paper=null,otherNode=null){
 if(key&&!stageScopeHas(key)){key=null;choice=null;paper=null}
 if(choice&&!archStageChoiceHas(choice))choice=null;
 if(paper&&(!key||!scopedBlock(key,choice).papers.includes(paper)))paper=null;
 if(paper&&key){
  const role=basisForScope(key,choice).has(paper)?'core':'other';
  if(!archPaperRoles.has(role)){archPaperRoles.add(role);legendOnly()}
 }
 archCarryNode=otherNode;networkCarry=null;
 architectureBlock=key;activeVariant=choice;openPublication=paper;openArchEdge=null;
 retainedArchPaper=paper&&!architectureMatches(paper)?paper:null;
 resetArchCamera('map');renderArchitecture();
}
function searchArchitecture(tokens){
 const options=[],needle=tokens.join(' ');
 function add(kind,id,title,caption,terms,rank){
  const t=norm(title),haystack=norm([title,...terms].join(' '));
  if(!tokens.every(q=>haystack.includes(q)))return;
  const priority=t===needle?0:t.startsWith(needle)?1:t.includes(needle)?2:3;
  options.push({kind,id,title,caption,priority,rank});
 }
 for(const [i,section] of archSections.entries()){
  if(!archStagePartHas(i))continue;
  const sectionName=archSemanticSectionTitle(i);
  add('archBlock','section'+i,sectionName,'Hauptblock',[],0);
  for(const key of section.modules){
   if(!archStageHas(key))continue;
   const block=archModules[key];
   const moduleName=archSemanticLabel(key);
   add('archBlock',key,moduleName,sectionName,[block.name,archSemanticDescription(key),sectionName,archSemanticProject(key)||'',...(archSemanticGuidance(key)||[])],0);
   for(const [j,v] of (archVariants[key]||[]).entries())if(archStageChoiceHas(key+'-'+j))
    add('archChoice',key+'-'+j,v[1],moduleName+' · Variante',[v[0],sectionName,archDoc.project[key+'-'+j]||''],1);
  }
 }
 const visibleAssignments=stagePaperAssignments();
 for(const p of D.papers){
  const label=D.paperLabels[p.id],keys=visibleAssignments.get(p.id);
  if(!keys?.length)continue;
  add('archPaper',p.id,label.title,p.cite+' · '+keys.map(k=>archSemanticLabel(k)).join(' · '),[p.cite,p.title,p.shortMethod,p.method,...label.keywords,...label.specificTerms],2);
 }
 options.sort((a,b)=>a.priority-b.priority||a.rank-b.rank||(a.kind==='archPaper'&&b.kind==='archPaper'?orderPapers(a.id,b.id):a.title.localeCompare(b.title,'de')));
 $('#matches').innerHTML=options.length?options.slice(0,35).map(o=>'<button type="button" data-kind="'+o.kind+'" data-find="'+esc(o.id)+'">'+esc(o.title)+'<small>'+esc(o.caption)+'</small></button>').join(''):'<div class="archNoResults">Keine Treffer</div>';
}
function openArchResult(kind,id){
 closeSearch();
 if(kind==='archBlock'){revealArchBlock(id);return}
 if(kind==='archChoice'){revealArchBlock(id.split('-')[0],id);return}
 if(architectureBlock&&scopedBlock(architectureBlock,activeVariant).papers.includes(id)){
  revealArchBlock(architectureBlock,activeVariant,id);return;
 }
 const keys=stageKeysForPaper(id);
 if(!keys.length){revealArchBlock(null);return}
 const template=Object.keys(archDoc.basis).find(scope=>{
  const [key,choice]=scope.split('-');
  return keys.includes(key)&&(choice===undefined||archStageChoiceHas(scope))&&archDoc.basis[scope][id];
 });
 const key=template?template.split('-')[0]:keys[0]||null;
 revealArchBlock(key,template?.includes('-')?template:null,id);
}
function resetArchCamera(which){Object.assign(archCameras[which],{x:0,y:0,z:1})}
function archView(which){
 const el=archRoot.querySelector('[data-surface="'+which+'"]');if(!el)return null;
 const [x,y,w,h]=el.dataset.bounds.split(' ').map(Number);
 const rect=el.getBoundingClientRect();
 if(!rect.width||!rect.height)return null;
 const scale=Math.min(rect.width/w,rect.height/h),c=archCameras[which];
 return {el,c,rect,w:rect.width/scale,h:rect.height/scale,cx:x+w/2,cy:y+h/2,scale};
}
function applyArchCamera(which){
 const v=archView(which);if(!v)return;
 const {c,w,h}=v;
 v.el.setAttribute('viewBox',[v.cx+c.x-w/(2*c.z),v.cy+c.y-h/(2*c.z),w/c.z,h/c.z].join(' '));
}
function resizeArchitecture(){
 const which='map';
 applyArchCamera(which);
}
function zoomArch(which,factor,x,y,previousX=x,previousY=y){
 const v=archView(which);if(!v)return;
 const c=v.c,z=Math.max(.5,Math.min(16,c.z*factor));
 const mx=v.rect.left+v.rect.width/2,my=v.rect.top+v.rect.height/2;
 x=x??mx;y=y??my;previousX=previousX??mx;previousY=previousY??my;
 c.x+=((previousX-mx)/c.z-(x-mx)/z)/v.scale;c.y+=((previousY-my)/c.z-(y-my)/z)/v.scale;
 c.z=z;resizeArchitecture();
}
function clearDiagramSelection(){
 if(!architectureBlock&&!activeVariant&&!openPublication&&!openArchEdge&&!archCarryNode)return false;
 const view=archView('map'),cam=view?.c;
 const keep=cam&&(cam.z!==1||cam.x!==0||cam.y!==0);
 const at=keep?{x:view.cx+cam.x,y:view.cy+cam.y,pixels:view.scale*cam.z}:null;
 revealArchBlock(null);
 // Paper annotations can change the drawing bounds. Keep a manually framed view in place.
 if(at){
  const next=archView('map');
  if(next){
   Object.assign(next.c,{x:at.x-next.cx,y:at.y-next.cy,z:Math.max(.5,Math.min(16,at.pixels/next.scale))});
   resizeArchitecture();
  }
 }
 return true;
}
function selectArch(el){
 const choice=el.dataset.choice||null;
 const key=el.dataset.block||choice.split('-')[0];
 if(architectureBlock===key&&activeVariant===choice)revealArchBlock(null);
 else revealArchBlock(key,choice);
 el.focus({preventScroll:true});
}
function focusPaperDetail(){$('#info').focus({preventScroll:true})}
function toggleArchPaper(el){
 openPublication=openPublication===el.dataset.archPaper?null:el.dataset.archPaper;openArchEdge=null;updateArchInfo();
}
function toggleArchRelation(el){
 openArchEdge=openArchEdge===el.dataset.relation?null:el.dataset.relation;openPublication=null;updateArchInfo();
}
archRoot.addEventListener('keydown',e=>{
 const surface=e.target.closest('[data-surface]');if(!surface)return;
 const which=surface.dataset.surface,el=e.target.closest('[data-block],[data-choice],[data-arch-paper],[data-relation]');
 if(e.key==='Escape'&&clearDiagramSelection()){
  e.preventDefault();e.stopPropagation();surface.focus({preventScroll:true});return;
 }
 if(el&&(e.key==='Enter'||e.key===' ')){
  e.preventDefault();el.dispatchEvent(new MouseEvent('click',{bubbles:true}));return;
 }
 if(['+','=','-','0'].includes(e.key)){
  e.preventDefault();if(e.key==='0'){resetArchCamera(which);resizeArchitecture()}else zoomArch(which,e.key==='-'?1/1.4:1.4);
 }else if(['ArrowUp','ArrowRight','ArrowDown','ArrowLeft'].includes(e.key)){
  const v=archView(which);e.preventDefault();
  const d=56/(v.scale*v.c.z);v.c.x+=({'ArrowRight':d,'ArrowLeft':-d}[e.key]||0);v.c.y+=({'ArrowDown':d,'ArrowUp':-d}[e.key]||0);applyArchCamera(which);
 }
});
archRoot.addEventListener('wheel',e=>{
 const el=e.target.closest('[data-surface]');if(!el||!(e.ctrlKey||e.metaKey)||!e.deltaY)return;
 e.preventDefault();zoomArch(el.dataset.surface,e.deltaY<0?1.14:1/1.14,e.clientX,e.clientY);
},{passive:false});
const archPointers=new Map();
let noArchClickUntil=0;
archRoot.addEventListener('click',e=>{
 if((e.detail||e.pointerType)&&Date.now()<noArchClickUntil&&e.target.closest('[data-surface]')){e.preventDefault();e.stopImmediatePropagation()}
},true);
archRoot.addEventListener('pointerdown',e=>{
 const el=e.target.closest('[data-surface]');if(!el||e.button!==0)return;
 if(!archPointers.size)noArchClickUntil=0;
 archPointers.set(e.pointerId,{el,x:e.clientX,y:e.clientY,startX:e.clientX,startY:e.clientY,drag:false});
 if([...archPointers.values()].filter(p=>p.el===el).length>1){
  for(const [id,p] of archPointers)if(p.el===el){p.drag=true;el.setPointerCapture(id)}
 }
});
archRoot.addEventListener('pointermove',e=>{
 const p=archPointers.get(e.pointerId);if(!p)return;
 const peer=[...archPointers.values()].find(t=>t!==p&&t.el===p.el);
 if(!p.drag&&!peer&&Math.hypot(e.clientX-p.startX,e.clientY-p.startY)<4)return;
 p.drag=true;p.el.classList.add('panning');
 if(!p.el.hasPointerCapture(e.pointerId))p.el.setPointerCapture(e.pointerId);
 if(peer){
  const a=Math.hypot(p.x-peer.x,p.y-peer.y),b=Math.hypot(e.clientX-peer.x,e.clientY-peer.y);
  if(a>1&&b>1)zoomArch(p.el.dataset.surface,b/a,(e.clientX+peer.x)/2,(e.clientY+peer.y)/2,(p.x+peer.x)/2,(p.y+peer.y)/2);
 }else zoomArch(p.el.dataset.surface,1,e.clientX,e.clientY,p.x,p.y);
 p.x=e.clientX;p.y=e.clientY;
});
function endArchPointer(e){
 const p=archPointers.get(e.pointerId);if(!p)return;archPointers.delete(e.pointerId);
 if(p.drag){noArchClickUntil=Date.now()+400;p.el.classList.remove('panning')}
}
window.addEventListener('pointerup',endArchPointer);
window.addEventListener('pointercancel',endArchPointer);
archRoot.addEventListener('pointerout',e=>{
 const p=archPointers.get(e.pointerId);if(p&&!p.drag&&!p.el.contains(e.relatedTarget))archPointers.delete(e.pointerId);
});
window.addEventListener('blur',()=>{archPointers.clear()});

let archLayoutFrame=0;
const architectureSizeChanged=()=>{
 if(!$('#panel').classList.contains('archActive')||(!architectureBlock&&$('#archPhases').dataset.stageSignature===stageDiagramKey())){resizeArchitecture();return}
 cancelAnimationFrame(archLayoutFrame);
 archLayoutFrame=requestAnimationFrame(renderArchitecture);
};
window.addEventListener('resize',architectureSizeChanged);
if(typeof ResizeObserver!=='undefined')new ResizeObserver(architectureSizeChanged).observe($('#visual'));
function alignMapToolbar(){
 const bar=document.querySelector('#panel .toolbar');
 const filters=bar.querySelector('.tools'),main=bar.querySelector('.mapCommonButtons'),local=bar.querySelector('.localControls');
 const style=getComputedStyle(bar),gap=parseFloat(style.columnGap)||0;
 const available=bar.getBoundingClientRect().width-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight)-parseFloat(style.borderLeftWidth)-parseFloat(style.borderRightWidth);
 const filterStyle=getComputedStyle(filters);
 const items=Array.from(filters.children);
 const filterWidth=items.reduce((sum,el)=>{
  const css=getComputedStyle(el);
  return sum+el.getBoundingClientRect().width+parseFloat(css.marginLeft||0)+parseFloat(css.marginRight||0);
 },0)+(items.length-1)*(parseFloat(filterStyle.columnGap)||0);
 const commands=main.getBoundingClientRect().width+local.getBoundingClientRect().width+gap;
 const layout=commands+filterWidth+gap<=available?'single':commands<=available?'two':'stacked';
 if(bar.dataset.arrangement===layout)return;
 bar.dataset.arrangement=layout; // «Gesamtnetz» stays left of the neighbourhood controls in every arrangement
}
function fitSearchWidth(){ // the field ends a little after its placeholder, as the select boxes end after their text
 const input=$('#search'),css=getComputedStyle(input),pen=document.createElement('canvas').getContext('2d');
 pen.font=css.fontStyle+' '+css.fontWeight+' '+css.fontSize+' '+css.fontFamily;
 const frame=css.boxSizing==='border-box'?['paddingLeft','paddingRight','borderLeftWidth','borderRightWidth'].reduce((sum,key)=>sum+parseFloat(css[key]),0):0;
 input.style.setProperty('--search-fit',Math.ceil(pen.measureText(input.placeholder).width+frame+6)+'px'); // the CSS keeps its narrow-screen caps
}
{ // the placeholder of the template names question, method and paper: a project without questions or methods drops their names
 const input=$('#search'),[lead,names]=input.placeholder.replace(' …','').split(': '),held=[topics.size,D.methodGroups.length+D.blocks.length,true];
 input.placeholder=lead+': '+names.split(', ').filter((_,i)=>held[i]).join(', ')+' …';
}
fitSearchWidth();
alignMapToolbar();
window.addEventListener('resize',alignMapToolbar);
if(typeof ResizeObserver!=='undefined'){
 const barObserver=new ResizeObserver(alignMapToolbar);
 for(const element of document.querySelectorAll('#panel .toolbar, #panel .mapCommonButtons, #panel .localControls, #panel .toolbar .tools > *'))barObserver.observe(element);
}

let firstArchitectureVisit=true;
const originalSearchHint=$('#search').placeholder,originalSearchLabel=$('#search').getAttribute('aria-label');

function setMapLayout(mode){
 if(!['architecture','clusters','radial'].includes(mode))return;
 const panel=$('#panel'),wasArch=panel.classList.contains('archActive');
 if(mode==='architecture'&&wasArch)return;
 if(mode!=='architecture'&&!wasArch&&mapLayoutMode===mode&&!S.localMode)return;
 const selected=S.sel,carried=networkCarry;
 if(S.localMode)exitLocalView();
 closeSearch();
 for(const btn of document.querySelectorAll('[data-map-layout]'))btn.setAttribute('aria-pressed',String(btn.dataset.mapLayout===mode));
 if(mode==='architecture'){
  if(firstArchitectureVisit){
   firstArchitectureVisit=false;
   // A direct transition from a selected paper must keep its full literature scope.
   if(!carried&&!selected)selectArchStage(archStageConfig.stages[0].id);
  }
  networkFilters={mode:S.paperColorMode,paper:readPaperFilters(),kinds:new Set(S.nodeKinds)};
  usePaperFilters(archPaperFilters,tierDefinitions.length?'tier':'year');
  $('#search').placeholder='Baustein oder Paper suchen …';$('#search').setAttribute('aria-label','Baustein oder Paper suchen');fitSearchWidth();
  panel.classList.add('archActive');legendOnly();
  if(carried){revealArchBlock(carried.key,carried.choice);return}
  if(selected&&originalWorks[selected]){openArchResult('archPaper',selected);return}
  revealArchBlock(null,null,null,selected);return;
 }
 if(wasArch){
  const paper=openPublication,node=archCarryNode,block=architectureBlock,choice=activeVariant;
  panel.classList.remove('archActive');
  $('#search').placeholder=originalSearchHint;$('#search').setAttribute('aria-label',originalSearchLabel);fitSearchWidth();
  archPaperFilters=readPaperFilters();
  S.nodeKinds=new Set(networkFilters.kinds);
  usePaperFilters(networkFilters.paper,networkFilters.mode);
  if(paper){
   if(S.sel!==paper)clearSelection();
   S.sel=paper;S.expanded.add(paper);networkCarry=null;
   setHash('paper',paper);
  }else if(node){S.sel=node;networkCarry=null}
  else{
   clearSelection();networkCarry=block?{key:block,choice}:null;setHash(null,'');
  }
  legendOnly();
 }
 mapLayoutMode=mode;
 if(S.sel){
  if(clusterScope&&clusterOf(S.sel)!==clusterScope)clusterScope='';
  S.nodeKinds.add(legendKindOf(S.sel));retainedFacetFocus=S.sel;
 }
 coordinates=getMapCoordinates();lastReadingCenter=null;clusterDrawKey='';radialBackgroundKey='';
 S.hover=S.hoverEdge=null;
 makeScene();fitBounds();cameraTo(1,S.fit.x,S.fit.y);
 if(S.sel)showAround(S.sel);
 paintNetwork();syncTopicTools();updateDetail();sizeMapWindow();
}

if(ARCH)initArchStageControls();else document.querySelector('[data-map-layout="architecture"]').remove();
for(const button of document.querySelectorAll('[data-map-layout]'))button.addEventListener('click',()=>setMapLayout(button.dataset.mapLayout));
/* Map script: label halos and labels by zoom, overview edge strength by type weight, the build-time overview captions,
   and a radial compact neighbour view with annular theme wedges and bundled inter-sector edges. */
const r2Weight=U.weights; // page edge type -> the project's edge type weight
const r2LabelPx=8; // smallest on-screen label font size (px) that is drawn
// Halos: a wide stroke in the map background colour (#f7faf5 light, --graph-bg dark) around the glyphs of each label,
// opaque so edges and tinted cluster areas do not show between letters. A dimmed node keeps its halo opaque: its
// shapes and ink dim (class r2dim) instead of the whole group, whose opacity the page sets to .60. A legend preview
// sets the group opacities itself, so r2dim rests while the preview lasts.
document.head.insertAdjacentHTML('beforeend','<style>#network.r2halo .nlabel{paint-order:stroke fill;stroke:#f7faf5;stroke-opacity:1;stroke-width:9px;stroke-linejoin:round}'+
 ':root[data-theme="dark"] #network.r2halo .nlabel{stroke:var(--graph-bg)}#network .nlabel.r2lodHidden{display:none}'+
 '#network:not([data-legend-preview]) .node.r2dim :is(circle,path,polygon,rect:not(.labelhit)){opacity:.6}'+
 '#network:not([data-legend-preview]) .node.r2dim .nlabel{fill-opacity:.6}<\/style>');

// 1 + 2: halos and labels by zoom follow the topic-cluster map and the compact view; overview edges get their type weight.
// Labels follow every highlight and every camera change (zoom buttons, wheel, minimap, fit button). A camera change
// that keeps the scale over the same node elements skips the walk, so a pan stays cheap; the tolerance absorbs the
// rounding by which cameraTo, deriving the scale from the zoom, can move an unchanged scale.
const r2Halo=()=>mapLayoutMode==='clusters'||Boolean(S.localMode&&S.localCompact);
let r2Walked=null; // node elements and scale of the last label walk
function r2Labels(){
 const edgeFocus=S.hoverEdge||S.edge,chosen=S.hover||S.sel,lit=new Set(chosen?[chosen]:[]),px=physicalScale(),halo=r2Halo();
 r2Walked={els:nodeEls,px};
 for(const e of scene.edges)if(e.id===edgeFocus||(!edgeFocus&&chosen&&(e.a===chosen||e.b===chosen))){lit.add(e.a);lit.add(e.b)}
 for(const [id,el] of nodeEls){
  const text=el.querySelector('.nlabel'),hit=el.querySelector('.labelhit');
  const hide=halo&&!lit.has(id)&&Number(text?.getAttribute('font-size'))*px<r2LabelPx;
  text?.classList.toggle('r2lodHidden',hide);if(hit)hit.style.display=hide?'none':'';
 }
}
const r2BaseCamera=applyCamera;
applyCamera=function(){
 r2BaseCamera();
 if(r2Walked?.els!==nodeEls||Math.abs(physicalScale()-r2Walked.px)>1e-9*r2Walked.px)r2Labels();
};
const r2BaseHighlight=highlight;
highlight=function(){
 r2BaseHighlight();
 const halo=r2Halo(),edgeFocus=S.hoverEdge||S.edge;
 svg.classList.toggle('r2halo',halo);r2Labels();
 for(const el of nodeEls.values()){const dim=halo&&el.style.opacity==='0.6';el.classList.toggle('r2dim',dim);if(dim)el.style.opacity=''}
 if(mapLayoutMode!=='clusters'||S.localMode)return;
 if(S.hover||S.sel||scene.edges.some(e=>e.id===edgeFocus))return; // a selection keeps the page's full-strength focus
 const scale=physicalScale();
 for(const w of scene.wires){
  const el=pathEls.get(w.e.id),k=r2Weight[w.e.t]||1;if(!el)continue;
  el.style.opacity=EDGE_REST*(k>=3?.6:k>=2?.3:.09);
  el.setAttribute('stroke-width',(k>=3?Math.max(2.2,1.1/scale):k>=2?Math.max(1.6,.6/scale):Math.max(1,.3/scale)).toFixed(2));
 }
};
// The Prüfstand filter dims, after every other emphasis, the nodes and edges whose items do not match; their class
// checkDim keeps them dimmed under a legend preview.
const checkBaseHighlight=highlight;
highlight=function(){
 checkBaseHighlight();
 svg.dataset.check=S.check;
 for(const w of scene.wires){
  const el=pathEls.get(w.e.id),dim=Boolean(el)&&!edgeChecks(w.e);
  if(el)el.classList.toggle('checkDim',dim);
  if(dim)el.style.opacity='.04';
 }
 for(const [id,el] of nodeEls){
  const dim=!nodeChecks(id);el.classList.toggle('checkDim',dim);
  if(dim){el.classList.remove('r2dim');el.style.opacity='.16'}
 }
};

// 3: on a map 740 px wide or wider, an overview caption stands at the centre of its caption box of the geometry (map
// units) in the size clusterNameSize; the fitted overview frame holds every caption at that size.
function r2GeometryCaption(c,scale){
 const q=c.caption;if(!q||!q.lines.length)return '';
 const [x0,y0,x1,y1]=q.box,size=clusterNameSize(scale),dy=size*1.12,x=(x0+x1)/2,y=(y0+y1)/2-(q.lines.length-1)*dy/2;
 return '<text class="geometryCaption" text-anchor="middle" dominant-baseline="central" font-size="'+size+'" font-weight="650" fill="'+c.color+'" stroke="var(--graph-cluster-halo,#fff)" stroke-width="'+size*.25+'" stroke-linejoin="round" paint-order="stroke">'+
  q.lines.map((l,i)=>'<tspan x="'+x+'" y="'+(y+i*dy)+'">'+esc(l)+'</tspan>').join('')+'</text>';
}
function r2CaptionText(c,lines,box,size,dy){
 const x=box.x+box.w/2;
 return '<text text-anchor="middle" font-size="'+size+'" font-weight="650" fill="'+c.color+'" stroke="var(--graph-cluster-halo,#fff)" stroke-width="'+size*.25+'" stroke-linejoin="round" paint-order="stroke">'+
  lines.map((l,i)=>'<tspan x="'+x+'" y="'+(box.y+size+i*dy)+'">'+esc(l)+(i<lines.length-1?' ':'')+'</tspan>').join('')+'</text>';
}
function r2Obstacles(){
 return scene.nodes.flatMap(n=>{const l=scene.labelMap?.get(n.id)?.box,r=nodeR(n.id);return [{x:n.x-r,y:n.y-r,w:2*r,h:2*r},...(l?[l]:[])]});
}
// Candidates come sorted by preference; the first one without any clash wins, otherwise the cheapest. Every
// readout-bar, caption, node or label hit counts per item and outweighs any preference.
function r2Pick(cands,w,h,gap,view,inFrame,obstacles,placed,badge,extra){
 let best=null,score=Infinity;
 for(const [x0,y0,pref] of cands){
  let px=x0,py=y0;
  if(inFrame){px=cap(px,view.x+gap,view.x+view.width-gap-w);py=cap(py,view.y+gap,view.y+view.height-gap-h)}
  const safe={x:px-gap,y:py-gap,w:w+2*gap,h:h+2*gap},hits=list=>list.reduce((s,o)=>s+(intersection(safe,o)>0),0);
  const clash=(badge&&intersection(safe,badge)>0?1e13:0)+hits(placed)*1e12+hits(obstacles)*1e11+(extra?extra({x:px,y:py,w,h}):0);
  if(!clash){best={x:px,y:py,w,h};break}
  if(clash+pref<score){score=clash+pref;best={x:px,y:py,w,h}}
 }
 placed.push(best);return best;
}
// Below a map width of 740 px (the radial view's wide test) the names are placed in the browser:
// around their regions, clear of each other, of nodes and of the other regions, wrapped narrower. Called per region in
// order, the returned function places each name after the ones before it.
const r2Narrow=()=>viewport().w<740;
function r2PlacedCaptions(regions,scale,view){
 const size=clusterNameSize(scale),dy=size*1.12,gap=4/scale,obstacles=r2Obstacles(),n=regions.length||1;
 const corner=$('.mapCorner').getBoundingClientRect(),[low,high]=[world(corner.left,corner.top),world(corner.right,corner.bottom)];
 const placed=[{x:low.x,y:low.y,w:high.x-low.x,h:high.y-low.y}]; // the map's buttons, which no name goes under
 const gx=regions.reduce((s,c)=>s+c.x,0)/n,gy=regions.reduce((s,c)=>s+c.y,0)/n;
 const adist=(a,b)=>Math.abs(Math.atan2(Math.sin(a-b),Math.cos(a-b)));
 return c=>{
  const f=outlineBox(c.outline);
  const width=Math.max(96/scale,Math.min(2*f.rx*.86,295/scale)),lines=themeLines(c.label,width,size);
  const w=Math.max(...lines.map(l=>themeTextCanvas.measureText(l).width)),h=dy*lines.length;
  const out=regions.length>1&&Math.hypot(c.x-gx,c.y-gy)>1?Math.atan2(c.y-gy,c.x-gx):-Math.PI/2;
  const inFrame=view.width>0&&c.x>=view.x&&c.x<=view.x+view.width&&c.y>=view.y&&c.y<=view.y+view.height;
  const cands=[[f.x-w/2,f.y0+Math.max(17,3/scale),.5]]; // the slot inside the top of the outline
  for(let i=0;i<24;i++){
   const t=i*Math.PI/12,nx=Math.cos(t),ny=Math.sin(t),[px,py]=outlineSupport(c.outline,nx,ny);
   const pref=.3*adist(t,-Math.PI/2)+.7*adist(t,out);
   // outward from the outline's farthest point in that direction, touching it, then farther out in steps of one
   // caption height when the nearer slots are taken
   for(const k of [0,1,2,3,5,8]){const s=Math.abs(nx)*w/2+Math.abs(ny)*h/2+gap+k*(h+gap);cands.push([px+nx*s-w/2,py+ny*s-h/2,pref+k*.45])}
  }
  cands.sort((a,b)=>a[2]-b[2]);
  const foreign=b=>{ // a name nearer to another region than to its own, or covering another region, costs
   const mx=b.x+b.w/2,my=b.y+b.h/2,own=outlineDistance(c.outline,mx,my);let cost=0;
   for(const o of regions){if(o===c)continue;if(outlineDistance(o.outline,mx,my)<own)cost+=1e14;
    for(const [px,py] of [[b.x,b.y],[b.x+b.w,b.y],[b.x,b.y+b.h],[b.x+b.w,b.y+b.h],[mx,my]])if(!outlineDistance(o.outline,px,py))cost+=4e3*b.w*b.h}
   return cost};
  return r2CaptionText(c,lines,r2Pick(cands,w,h,gap,view,inFrame,obstacles,placed,null,foreign),size,dy);
 };
}
// Sub-theme regions: dashed outlines inside their cluster's outline with their caption at a fixed screen size, drawn on
// the topic-cluster map only once the camera has zoomed in beyond the fitted overview (S.zoom 1). The outlines belong
// to #clusterBands; the captions to #subregionCaptions over edges and nodes, their last line just above the anchor.
const SUBREGION_ZOOM=1.6,SUBREGION_CAPTION_PX=11;
function r2Subregions(regions,scale){
 if(mapLayoutMode!=='clusters'||!(S.zoom>SUBREGION_ZOOM))return ['',''];
 const shown=new Set(regions.map(c=>c.key)),size=SUBREGION_CAPTION_PX/scale,dy=size*1.12,items=Object.values(clusterAtlas.subregions||{}).filter(s=>shown.has(s.cluster));
 return [items.map(s=>'<g data-subregion="'+esc(s.key)+'" aria-label="'+esc(s.label)+'"><path d="'+outlinePath(s.outline)+'" fill="'+s.color+'" stroke="'+s.color+'"/></g>').join(''),
  items.map(s=>{
   const [x,y]=s.anchor,last=y-size*.3;
   return '<text data-subregion-caption="'+esc(s.key)+'" text-anchor="middle" font-size="'+size+'" fill="'+s.color+'" stroke-width="'+size*.5+'">'+
    s.caption.map((l,i)=>'<tspan x="'+x+'" y="'+(last-(s.caption.length-1-i)*dy)+'">'+esc(l)+'</tspan>').join('')+'</text>';
  }).join('')];
}
const subregionCaptions=html=>{const box=$('#subregionCaptions');if(html||box.firstChild)box.innerHTML=html}; // the radial and compact drawings of #clusterBands empty them
function r2DrawOverview(holder,regions){
 const scale=physicalScale(),view=svg.viewBox.baseVal,narrow=r2Narrow();
 const frame=narrow?['n',lastGeometry,...[view.x,view.y,view.width,view.height].map(x=>Math.round(x*scale))]:[];
 const key=['o',scale.toPrecision(6),S.zoom>SUBREGION_ZOOM,...frame,...regions.map(c=>c.key)].join('|');
 if(key===clusterDrawKey)return;
 clusterDrawKey=key;
 const caption=narrow?r2PlacedCaptions(regions,scale,view):c=>r2GeometryCaption(c,scale),[bands,captions]=r2Subregions(regions,scale);
 holder.innerHTML=regions.map(c=>'<g data-region="'+esc(c.key)+'" aria-label="'+esc(c.label)+'"><path d="'+outlinePath(c.outline)+'" fill="'+c.color+'" fill-opacity=".045" stroke="'+c.color+'" stroke-opacity=".62" stroke-width="1.15" vector-effect="non-scaling-stroke"/>'+
  caption(c)+'</g>').join('')+bands;
 subregionCaptions(captions);
}
const r2BaseFit=fitBounds;
fitBounds=function(){ // the fitted overview holds the base frame and every shown caption at its screen size (8 px margin)
 r2BaseFit();
 if(mapLayoutMode!=='clusters'||S.localMode||!S.fit)return; // a filtered overview draws the captions of its regions too
 const f=S.fit,v=viewport();
 if(r2Narrow()){ // names placed in the browser: room for two caption lines on every side
  const asp=v.w/v.h;let W=f.w;
  for(let i=0;i<3;i++)W=f.w+2*2.6*clusterNameSize(v.w/W)*Math.max(1,asp);
  S.fit={x:f.x,y:f.y,w:W,h:W/asp};return;
 }
 // A caption takes its largest screen size at the scale of the base frame: the fit only zooms out from there.
 const px=clusterNameSize(v.w/f.w)*v.w/f.w,items=[[-f.w/2,f.w/2,-f.h/2,f.h/2,0,0,0,0]];
 themeTextCanvas.font='650 '+px+'px "Segoe UI",Arial,sans-serif';
 for(const c of activeRegions()){
  const q=c.caption;if(!q||!q.lines.length)continue;
  const x=(q.box[0]+q.box[2])/2-f.x,y=(q.box[1]+q.box[3])/2-f.y;
  const w=Math.max(...q.lines.map(l=>themeTextCanvas.measureText(l).width))/2+8,h=px*1.12*q.lines.length/2+8;
  const corner=x>0&&(y+f.h/2)*v.w/f.w<150?40:0; // beside the map's buttons in the upper right corner
  items.push([x,x,y,y,-w,w+corner,-h,h]);
 }
 const need=Math.max(...items.map(item=>r2Need(item,v.w/2,v.h/2,null)));
 if(need>0)S.fit={x:f.x,y:f.y,w:need*v.w,h:need*v.h};
};

// 4: compact view. The layout works in a "squeezed" space (x divided by SX, the pane's aspect) where rings are
// circles and the pane is about square; boxes stay axis-aligned there, so disjoint angular ranges or disjoint
// radial ranges guarantee that nothing overlaps.
function r2WedgePath(c){
 const g=c.wedge,X=c.x+c.fx,Y=c.y+c.fy,large=g.a1-g.a0>Math.PI?1:0;
 const pt=(r,a)=>(X+g.SX*r*Math.cos(a)).toFixed(1)+' '+(Y+r*Math.sin(a)).toFixed(1),arc=r=>(g.SX*r).toFixed(1)+' '+r.toFixed(1)+' 0 '+large;
 return 'M'+pt(g.rin,g.a0)+'L'+pt(g.rout,g.a0)+'A'+arc(g.rout)+' 1 '+pt(g.rout,g.a1)+'L'+pt(g.rin,g.a1)+'A'+arc(g.rin)+' 0 '+pt(g.rin,g.a0)+'Z';
}
function r2DrawCompact(holder,regions){
 const scale=physicalScale(),size=clusterNameSize(scale),dy=size*1.12,view=svg.viewBox.baseVal,gap=4/scale;
 const rb=$('#readout').getBoundingClientRect(),fr=svg.getBoundingClientRect();
 const badge=rb.width&&rb.height&&fr.width?{x:view.x+(rb.left-fr.left)/scale,y:view.y+(rb.top-fr.top)/scale,w:rb.width/scale,h:rb.height/scale}:null;
 const settle=typeof settleCompactCaptions==='function'?settleCompactCaptions:null;
 const key=['c',badge?[badge.x,badge.y,badge.w,badge.h].map(v=>Math.round(v*scale)).join('/'):'',lastGeometry,Math.round(size*5),
  ...[view.x,view.y,view.width,view.height].map(x=>Math.round(x*scale)),...regions.map(c=>[c.key,c.x,c.y,c.sid].join('/'))].join('|');
 if(key===clusterDrawKey){if(settle&&holder.compactCaptionNodes!==$('#nodes').firstElementChild)settle(holder);return}
 clusterDrawKey=key;
 const obstacles=r2Obstacles(),placed=[];
 holder.innerHTML=regions.map(c=>{
  const g=c.wedge,X=c.x+c.fx,Y=c.y+c.fy,span=g.a1-g.a0,mid=(g.a0+g.a1)/2;
  const lines=themeLines(c.label,240/scale,size),w=Math.max(...lines.map(l=>themeTextCanvas.measureText(l).width)),h=dy*lines.length;
  const inFrame=view.width>0&&c.x>=view.x&&c.x<=view.x+view.width&&c.y>=view.y&&c.y<=view.y+view.height;
  const cands=[];
  for(const f of [0,-.25,.25,-.4,.4,-.5,.5])for(let k=0;k<4;k++){
   const t=mid+f*span,ux=Math.cos(t),uy=Math.sin(t);let nx=ux/g.SX,ny=uy;const nl=Math.hypot(nx,ny);nx/=nl;ny/=nl;
   const s=Math.abs(nx)*w/2+Math.abs(ny)*h/2+2*gap+k*h*.7;
   cands.push([X+g.SX*g.rout*ux+nx*s-w/2,Y+g.rout*uy+ny*s-h/2,Math.abs(f)*4+k]);
  }
  cands.sort((a,b)=>a[2]-b[2]);
  const box=r2Pick(cands,w,h,gap,view,inFrame,obstacles,placed,badge,null);
  return '<g data-region="'+esc(c.key)+'" aria-label="'+esc(c.label)+'"><path d="'+r2WedgePath(c)+'" stroke-linejoin="round" fill="'+c.color+'" fill-opacity=".045" stroke="'+c.color+'" stroke-opacity=".62" stroke-width="1.15" vector-effect="non-scaling-stroke"/>'+
   r2CaptionText(c,lines,box,size,dy)+'</g>';
 }).join('');
 if(settle)settle(holder);
}
const r2BaseDraw=drawClusterRegions;
drawClusterRegions=function(){
 const compact=S.localMode&&S.localCompact;
 if(compact||mapLayoutMode==='radial')subregionCaptions('');
 if(mapLayoutMode==='radial'&&!compact)return r2BaseDraw();
 const regions=activeRegions();
 if(compact&&!(regions[0]&&regions[0].wedge))return r2BaseDraw();
 const holder=$('#clusterBands');holder.removeAttribute('data-radial');
 return compact?r2DrawCompact(holder,regions):r2DrawOverview(holder,regions);
};

// Layout and framing share one model: the selection sits in the pane's centre; an item is [x0,x1,y0,y1] world units
// relative to it plus [a,b,c,d], a screen-pixel offset box (captions keep their screen size). r2Need: the world
// units per pixel an item needs to stay inside the pane (half sizes W, H) and off the readout bar (above its top or
// right of its right end, whichever allows more zoom); the zoom is the inverse of the largest need.
function r2Bar(v){ // the selection readout over the map, in screen pixels relative to the pane's centre, with a margin
 const rb=$('#readout').getBoundingClientRect(),fr=svg.getBoundingClientRect();
 return rb.width&&rb.height&&fr.width?[rb.left-fr.left-v.w/2-6,rb.right-fr.left-v.w/2+6,rb.top-fr.top-v.h/2-6,rb.bottom-fr.top-v.h/2+6]:null;
}
function r2Need([x0,x1,y0,y1,a,b,c,d],W,H,bar){
 const q=(u,l)=>u>0?u/Math.max(1,l):0,o=(u,l)=>u>0?(l>0?u/l:1e9):l<0?1e9:0; // s*u<=l for every zoom s up to 1/need
 return Math.max(q(x1,W-b),q(-x0,W+a),q(y1,H-d),q(-y0,H+c),bar?Math.min(o(y1,bar[2]-d),o(-x0,a-bar[1])):0);
}
function r2CapSize(label,s){ // screen size of a compact caption at scale s (r2DrawCompact's font and line width)
 const size=clusterNameSize(s),lines=themeLines(label,240/s,size);
 return {cw:Math.max(...lines.map(l=>themeTextCanvas.measureText(l).width))*s,ch:size*1.12*lines.length*s};
}
function r2CapSlots(g,X,Y,cw,ch){ // caption slots outside a wedge's outer arc (X, Y: its centre), in r2DrawCompact's order
 return [0,-.25,.25,-.4,.4,-.5,.5].map(f=>{
  const t=(g.a0+g.a1)/2+f*(g.a1-g.a0),ux=Math.cos(t),uy=Math.sin(t);let nx=ux/g.SX,ny=uy;const nl=Math.hypot(nx,ny);nx/=nl;ny/=nl;
  const o=Math.abs(nx)*cw/2+Math.abs(ny)*ch/2+8,x=X+g.SX*g.rout*ux,y=Y+g.rout*uy;return [x,x,y,y,nx*o-cw/2,nx*o+cw/2,ny*o-ch/2,ny*o+ch/2];
 });
}
// Order on a ring: map entities (works, resources) first, in the page's own orderPapers order, then the other nodes by
// id. A page's orderPapers may index papers directly, so it only ever compares two entities; keeping the two groups
// apart keeps the order consistent whatever keys the page's comparator uses.
function r2Order(a,b){
 const ea=Object.hasOwn(papers,a),eb=Object.hasOwn(papers,b);
 return ea&&eb?orderPapers(a,b):eb-ea||a.localeCompare(b,'en');
}
// Each theme gets its own radii: per hop depth the smallest at which its labels fit its sector, on as few sub-rings
// as fit. Sector angles start sublinear in the labels' size, then shift towards the themes that need the most
// zoom-out (their nodes, labels, outer arc and best caption slot).
compactThemeMap=function(anchor,paths,source){
 const TAU=2*Math.PI,GAP=10,PADW=12,centre=source.get(anchor),cx=centre.x,cy=centre.y,v=viewport(),Wh=v.w/2-8,Hh=v.h/2-8;
 const SX=Math.max(1,Wh/Hh);
 const cells=new Map([[anchor,{x:cx,y:cy}]]),boxes=new Map(),regions=new Map(),theme=new Map(),lists=new Map(),count=new Map(),sectors=new Map();
 const aq={m:labelMetrics(anchor),r:nodeR(anchor)},am=aq.m;
 for(const [id,p] of paths){
  const k=clusterOf(id);theme.set(id,k);if(id===anchor)continue;
  if(!lists.has(k)){lists.set(k,[]);regions.set(k,{...clusterInfo(id),key:k})}
  const l=lists.get(k);(l[p.d]||(l[p.d]=[])).push({id,p,m:labelMetrics(id),r:nodeR(id)});count.set(k,(count.get(k)||0)+1);
 }
 for(const l of lists.values())for(const list of l)if(list)list.sort((a,b)=>relationRank(a.p.t)-relationRank(b.p.t)||r2Order(a.id,b.id));
 // The selection's label sits left or right of it, so the rings only have to clear a flat box around the centre.
 const anchorOpts=[{x:cx+aq.r+12,y:cy-am.h/2,align:'start'},{x:cx-aq.r-12-am.w,y:cy-am.h/2,align:'end'}];
 const Xa=(aq.r+12+am.w)/SX+4,Ya=Math.max(am.h/2,aq.r)+4;
 boxes.set(anchor,{...am,visible:true,noObstacle:true,align:'start',box:{x:anchorOpts[0].x,y:anchorOpts[0].y,w:am.w,h:am.h}});
 const finish=()=>{neighborEllipseMaps.set(cells,{regions,boxes,aspect:v.w/v.h,initial:new Map([...cells].map(([id,p])=>[id,{...p}])),r2:{anchor,SX,theme,sectors}});return cells};
 if(!lists.size)return finish();
 // Themes go round the circle in the direction of their overview cluster as seen from the selection's cluster;
 // themes without such a direction (the selection's own) take the middle of the widest free gap.
 const atlas=clusterAtlas.groups,own=atlas[clusterOf(anchor)],dir=new Map();
 for(const k of lists.keys()){const g=atlas[k];if(g&&own&&g!==own)dir.set(k,Math.atan2(g.y-own.y,(g.x-own.x)/SX))}
 for(const k of lists.keys()){
  if(dir.has(k))continue;
  const a=[...dir.values()].sort((x,y)=>x-y);let t=-Math.PI/2,widest=-1;
  for(let i=0;i<a.length;i++){const lo=a[i],hi=i+1<a.length?a[i+1]:a[0]+TAU;if(hi-lo>widest){widest=hi-lo;t=(lo+hi)/2}}
  dir.set(k,t);
 }
 const norm2=a=>((a%TAU)+TAU)%TAU,keys=[...lists.keys()].sort((a,b)=>norm2(dir.get(a))-norm2(dir.get(b)));
 const ext=q=>((q.r+8+q.m.w)/SX+q.m.h)/2+GAP;
 // Node at squeezed radius R and angle th; label outward (right half: right of the node, left half: left of it),
 // lifted on the upper half and lowered on the lower half so incoming edges pass beside it. lo/hi: angular range
 // of node and label in squeezed space; din/dout: their nearest and farthest distance from the selection.
 function geo(q,R,th){
  const ux=Math.cos(th),uy=Math.sin(th),x=cx+SX*R*ux,y=cy+R*uy,right=ux>=0,m=q.m,r=q.r;
  const lb={x:right?x+r+8:x-r-8-m.w,y:y-m.h/2+(m.h/2-Math.min(m.h/2,r+4))*uy,w:m.w,h:m.h};
  const x0=(Math.min(x-r,lb.x)-cx)/SX,x1=(Math.max(x+r,lb.x+lb.w)-cx)/SX,y0=Math.min(y-r,lb.y)-cy,y1=Math.max(y+r,lb.y+lb.h)-cy;
  let lo=Infinity,hi=-Infinity,dout=0;
  for(const px of [x0,x1])for(const py of [y0,y1]){const a=th+Math.atan2(py*ux-px*uy,px*ux+py*uy);lo=Math.min(lo,a);hi=Math.max(hi,a);dout=Math.max(dout,px*px+py*py)}
  return {q,x,y,th,right,lb,lo,hi,din:Math.hypot(Math.max(x0,0,-x1),Math.max(y0,0,-y1)),dout:Math.sqrt(dout)};
 }
 // One sub-ring in [a0,a1]: as many of the list's leading nodes as fit, angular ranges in order with GAP world
 // units between neighbours (the angle that takes depends on the direction), then the spare angle spread so the
 // ring fills its sector.
 function ring(list,R,a0,a1){
  const pad=t=>GAP/R/Math.hypot(SX*Math.sin(t),Math.cos(t)),out=[];let cur=a0;
  for(const q of list){const p=pad(cur);let th=cur+p,g=geo(q,R,th);for(let k=0;k<12&&g.lo<cur+p-1e-6;k++){th+=cur+p-g.lo+1e-5;g=geo(q,R,th)}if(g.hi+pad(g.hi)>a1)break;out.push(g);cur=g.hi}
  const slack=a1-pad(a1)-cur,moved=out.map((g,j)=>geo(g.q,R,g.th+slack*(j+.5)/out.length));
  return out.length&&moved.every((g,j)=>(!j||g.lo>=moved[j-1].hi+pad(g.lo))&&g.hi+pad(g.hi)<=a1)?moved:out;
 }
 const bar=r2Bar(v),need=it=>r2Need(it,Wh,Hh,bar),caps=new Map();
 const demand=gs=>gs.reduce((d,g)=>{const r=g.q.r,l=g.lb;return Math.max(d,need([Math.min(g.x-r,l.x)-cx,Math.max(g.x+r,l.x+l.w)-cx,Math.min(g.y-r,l.y)-cy,Math.max(g.y+r,l.y+l.h)-cy,0,0,0,0]))},0);
 // Smallest radius outside lim at which a sub-ring takes nodes from the front of list (all of them with all).
 function ringAt(list,lim,a0,a1,all){
  let R=Math.max(lim+GAP+20,all?.9*list.reduce((s,q)=>s+ext(q),0)/(a1-a0):0),g=[];
  for(let it=0;it<80;it++){g=ring(list,R,a0,a1);if(!g.length||all&&g.length<list.length){R*=1.04+.3*(list.length-g.length)/list.length;continue}const d=lim+GAP-Math.min(...g.map(x=>x.din));if(d<=.5)break;R+=d}
  if(!g.length)g=[geo(list[0],R,(a0+a1)/2)]; // a sector too narrow even far out still places its node
  return {g,lim:Math.max(...g.map(x=>x.dout))};
 }
 // One theme in [a0,a1]: per hop depth, sub-rings from the inside out, each taking as many of the remaining nodes
 // (in order) as fit at the smallest radius that clears everything inside it (the selection's box first); a
 // last sub-ring that would hold only a few nodes is merged into the one before when that ends nearer.
 function pack(k,a0,a1){
  let lim=0;for(let i=0;i<=12;i++){const t=a0+(a1-a0)*i/12;lim=Math.max(lim,Math.min(Xa/(Math.abs(Math.cos(t))||1e-9),Ya/(Math.abs(Math.sin(t))||1e-9)))}
  const out=[],clear=lim;
  for(const list of lists.get(k)){
   let rest=list||[];
   while(rest.length){
    let a=ringAt(rest,lim,a0,a1);const left=rest.length-a.g.length;
    if(left&&left<=a.g.length){const b=ringAt(rest,lim,a0,a1,true);if(b.g.length===rest.length&&b.lim<=ringAt(rest.slice(a.g.length),a.lim,a0,a1).lim)a=b}
    out.push(...a.g);lim=a.lim;rest=rest.slice(a.g.length);
   }
  }
  // its wedge: the sector trimmed to the content plus a margin, from inside the labels to PADW beyond them
  const rin=Math.max(clear+4,Math.min(...out.map(g=>g.din))-PADW),pa=PADW/rin,rout=Math.max(...out.map(g=>g.dout))+PADW;
  const wg={a0:Math.max(a0,Math.min(...out.map(g=>g.lo))-pa),a1:Math.min(a1,Math.max(...out.map(g=>g.hi))+pa),rin,rout,SX};
  const cap=caps.get(k)||caps.set(k,r2CapSize(regions.get(k).label,.5)).get(k);let dm=demand(out);
  for(let i=0;i<=12;i++){const t=wg.a0+(wg.a1-wg.a0)*i/12,x=SX*rout*Math.cos(t),y=rout*Math.sin(t);dm=Math.max(dm,need([x,x,y,y,0,0,0,0]))} // outer arc
  dm=Math.max(dm,Math.min(...r2CapSlots(wg,0,0,cap.cw,cap.ch).map(need)));
  return {a0,a1,out,dm,wedge:wg};
 }
 // Spans start sublinear in the labels' size: a large theme spreads over more sub-rings, a single node cannot.
 const K=keys.length,GA=.03,want=keys.map(k=>lists.get(k).flat().reduce((s,q)=>s+ext(q),0)**.6),total=want.reduce((s,x)=>s+x,0);
 const span=want.map(n=>(TAU-K*GA)*n/total);
 function layout(){
  let start=0,ss=0,sc=0;const a0=[];
  keys.forEach((k,i)=>{a0.push(start+GA/2);const d=dir.get(k)-(start+GA/2+span[i]/2);ss+=count.get(k)*Math.sin(d);sc+=count.get(k)*Math.cos(d);start+=span[i]+GA});
  const phi=Math.atan2(ss,sc);return keys.map((k,i)=>pack(k,a0[i]+phi,a0[i]+phi+span[i]));
 }
 const worst=r=>Math.max(...r.map(x=>x.dm));let res=layout(),top=res;
 for(let it=0;it<4&&K>1;it++){
  const mean=res.reduce((s,r)=>s+r.dm,0)/K;res.forEach((r,i)=>{span[i]*=r.dm/mean});
  const sum=span.reduce((s,x)=>s+x,0);span.forEach((x,i)=>{span[i]=x*(TAU-K*GA)/sum});
  res=layout();if(worst(res)<worst(top))top=res;
 }
 res=top;
 // Then the theme with the largest demand grows by d, taken from the nearest theme on that side that can spare it
 // (the themes in between turn by d), while that lowers the largest demand; d halves when nothing helps. A narrow
 // theme thus gets the angle its labels need near the centre instead of being pushed outwards.
 let budget=Math.max(40,Math.round(9000/paths.size));
 const grow=(i,d,dir,w)=>{ // theme i grows by d at its end (dir 1) or its start (dir -1)
  const R=res[i],next=res.slice();next[i]=pack(keys[i],dir>0?R.a0:R.a0-d,dir>0?R.a1+d:R.a1);budget--;
  for(let m=1;m<K&&next[i].dm<w-1e-6;m++){
   const j=(i+dir*m+K)%K,r=res[j];
   if(r.a1-r.a0-d>=.1){const c=next.slice();c[j]=pack(keys[j],dir>0?r.a0+d:r.a0,dir>0?r.a1:r.a1-d);budget--;if(worst(c)<w-1e-6)return c}
   next[j]=pack(keys[j],r.a0+dir*d,r.a1+dir*d);budget--;if(next[j].dm>=w-1e-6)break;
  }
  return null;
 };
 for(let d=.3;K>1&&d>.015&&budget>0;){
  const w=worst(res),i=res.findIndex(r=>r.dm===w);let next=null;
  for(const dir of [1,-1])if(!next&&budget>0)next=grow(i,d,dir,w);
  if(next)res=next;else d/=2;
 }
 const placed=res.flatMap(r=>r.out);
 for(const g of placed){cells.set(g.q.id,{x:g.x,y:g.y});boxes.set(g.q.id,{...g.q.m,visible:true,align:g.right?'start':'end',box:g.lb})}
 // The selection's own label goes to the side that the fewest first-ring arrows cross.
 const ends=placed.filter(g=>g.q.p.d===1);let best=null;
 anchorOpts.forEach((o,i)=>{const b={x:o.x,y:o.y,w:am.w,h:am.h},n=ends.filter(g=>clipLength(cx,cy,g.x,g.y,b)>0).length+i*.01;if(!best||n<best.n)best={n,b,align:o.align}});
 boxes.set(anchor,{...am,visible:true,noObstacle:true,align:best.align,box:best.b});
 keys.forEach((k,i)=>{
  const s=res[i].wedge;sectors.set(k,s);
  let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity;
  for(let j=0;j<=24;j++)for(const r of [s.rin,s.rout]){const t=s.a0+(s.a1-s.a0)*j/24,x=cx+SX*r*Math.cos(t),y=cy+r*Math.sin(t);x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y)}
  const region=regions.get(k),CAP=70;
  Object.assign(region,{x:(x0+x1)/2,y:(y0+y1)/2,rx:(x1-x0)/2+CAP,ry:(y1-y0)/2+CAP,wedge:{...s},sid:[s.a0,s.a1,s.rin,s.rout,SX].map(x=>x.toFixed(3)).join(',')});
  region.fx=cx-region.x;region.fy=cy-region.y;
 });
 return finish();
};
// Compact framing: the selection in the pane's centre at the largest zoom (at most maxScale) at which every node,
// label and wedge, and per wedge the first caption slot that costs no zoom (else the cheapest), fit (r2Need).
const r2BaseFrame=frameLocalNodes;
frameLocalNodes=function(maxScale){
 const meta=S.localMode&&S.localCompact&&localPositions&&neighborEllipseMaps.get(localPositions),p=meta&&meta.r2&&localPositions.get(meta.r2.anchor);
 if(!p||!scene.nodes.length)return r2BaseFrame(maxScale);
 if(!S.fit)fitBounds();
 const v=viewport(),bar=r2Bar(v),need=it=>r2Need(it,v.w/2-8,v.h/2-8,bar),labels=labelPositions(scene.nodes),wedges=[...meta.regions.values()].filter(c=>c.wedge),items=[];
 const add=(x0,x1,y0,y1)=>items.push([x0-p.x,x1-p.x,y0-p.y,y1-p.y,0,0,0,0]),zoom=list=>Math.max(.02,Math.min(maxScale,1/Math.max(1e-9,...list.map(need))));
 for(const n of scene.nodes){const r=nodeR(n.id),b=labels.get(n.id)?.box;add(n.x-r,n.x+r,n.y-r,n.y+r);if(b)add(b.x,b.x+b.w,b.y,b.y+b.h)}
 for(const c of wedges){const g=c.wedge;for(let i=0;i<=12;i++){const t=g.a0+(g.a1-g.a0)*i/12,x=c.x+c.fx+g.SX*g.rout*Math.cos(t),y=c.y+c.fy+g.rout*Math.sin(t);add(x,x,y,y)}}
 const s0=zoom(items);
 for(const c of wedges){
  const {cw,ch}=r2CapSize(c.label,s0),slots=r2CapSlots(c.wedge,c.x+c.fx-p.x,c.y+c.fy-p.y,cw,ch);
  items.push(slots.find(it=>zoom([it])>=s0-1e-9)||slots.reduce((a,b)=>need(a)<=need(b)?a:b));
 }
 cameraTo(nativeZoom()*zoom(items),p.x,p.y);
};
// Compact edges: straight from the selection and inside a theme; between themes a closed-form B-spline through
// control points on the two sectors' inner arcs (beta 0.85). Null after a drag, so the page's router takes over.
function r2Basis(P){
 const out=[P[0],[(5*P[0][0]+P[1][0])/6,(5*P[0][1]+P[1][1])/6]],n=P.length;
 for(let i=0;i<n-1;i++){
  const a=P[i],b=P[i+1],c=P[Math.min(i+2,n-1)],s=out[out.length-1];
  const c1=[(2*a[0]+b[0])/3,(2*a[1]+b[1])/3],c2=[(a[0]+2*b[0])/3,(a[1]+2*b[1])/3],e=[(a[0]+4*b[0]+c[0])/6,(a[1]+4*b[1]+c[1])/6];
  for(let k=1;k<=6;k++){const t=k/6,u=1-t;out.push([0,1].map(j=>u*u*u*s[j]+3*u*u*t*c1[j]+3*u*t*t*c2[j]+t*t*t*e[j]))}
 }
 out.push(P[n-1]);return out;
}
function r2Trim(pts,ra,rb){
 const cut=(p,from,r)=>{let i=1;while(i<p.length-1&&Math.hypot(p[i][0]-from[0],p[i][1]-from[1])<=r)i++;
  const q=p[i],len=Math.hypot(q[0]-from[0],q[1]-from[1])||1,t=Math.min(r,len*.45)/len;return [[from[0]+(q[0]-from[0])*t,from[1]+(q[1]-from[1])*t],...p.slice(i)]};
 let p=cut(pts,pts[0],ra);p=cut(p.slice().reverse(),pts[pts.length-1],rb).reverse();
 return p.map(q=>[Math.round(q[0]*10)/10,Math.round(q[1]*10)/10]);
}
function r2CompactWires(){
 const meta=neighborEllipseMaps.get(coordinates);if(!meta||!meta.r2)return null;
 for(const n of scene.nodes){const p=meta.initial.get(n.id);if(!p||Math.abs(p.x-n.x)>.5||Math.abs(p.y-n.y)>.5)return null}
 const z=meta.r2,c0=meta.initial.get(z.anchor),pos=new Map(scene.nodes.map(n=>[n.id,n])),cache=new Map();if(!c0)return null;
 const port=k=>{const s=z.sectors.get(k),r=s.rin*.9,t=(s.a0+s.a1)/2;return [c0.x+z.SX*r*Math.cos(t),c0.y+r*Math.sin(t)]};
 for(const e of scene.edges){
  const a=pos.get(e.a),b=pos.get(e.b),ka=z.theme.get(e.a),kb=z.theme.get(e.b);if(!a||!b)return null;
  let pts=[[a.x,a.y],[b.x,b.y]];
  if(e.a!==z.anchor&&e.b!==z.anchor&&ka!==kb&&z.sectors.get(ka)?.rin&&z.sectors.get(kb)?.rin){
   const P=[pts[0],port(ka),port(kb),pts[1]],n=P.length-1;
   pts=r2Basis(P.map((p,i)=>[0,1].map(j=>.85*p[j]+.15*(P[0][j]+(P[n][j]-P[0][j])*i/n))));
  }
  cache.set(e.id,bakedRoute({points:r2Trim(pts,nodeR(e.a)+1,nodeR(e.b)+2)},false));
 }
 return cache;
}
$('#localMode').onclick=toggleLocalMode;initDepthInput();$('#localCompact').onclick=toggleLocalCompact;
initPaperFacets();initTopicTools();initLegends();initLegendPreview();initLegendHelp();sizeMapWindow();
if(location.hash){makeScene();fitAll();readRoute()}else home(true);
document.documentElement.dataset.ready='true'; // start-up done: the first map is painted
if(typeof ResizeObserver!=='undefined'){
 const panelObserver=new ResizeObserver(()=>requestAnimationFrame(sizeMapWindow));
 panelObserver.observe(document.querySelector('.toolbar'));panelObserver.observe(document.querySelector('.legendbar'));
} 
