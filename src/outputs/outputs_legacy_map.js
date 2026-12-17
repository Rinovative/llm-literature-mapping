/* Map page script (embedded by outputs_legacy_map.py before the page's start-up calls, inside the main script):
   label halos and labels by zoom, overview edge strength by type weight, overview captions outside the ellipses,
   and a radial compact neighbour view with annular theme wedges and bundled inter-sector edges. */
const r2Weight=__EDGE_TYPE_WEIGHTS__; // edge type -> weight, substituted by the embedding function
const r2LabelPx=8; // smallest on-screen label font size (px) that is drawn
// Halos: a wide stroke in the map background colour (#f7faf5 light, --graph-bg dark) around the glyphs of each label,
// opaque so edges and tinted cluster areas do not show between letters. A dimmed node keeps its halo opaque: its
// shapes and ink dim (class r2dim) instead of the whole group, whose opacity the page sets to .60. A legend preview
// sets the group opacities itself, so r2dim rests while the preview lasts.
document.head.insertAdjacentHTML('beforeend','<style>#network.r2halo .nlabel{paint-order:stroke fill;stroke:#f7faf5;stroke-opacity:1;stroke-width:9px;stroke-linejoin:round}'+
 ':root[data-theme="dark"] #network.r2halo .nlabel{stroke:var(--graph-bg)}#network .nlabel.r2lodHidden{display:none}'+
 '#network:not([data-legend-preview]) .node.r2dim :is(circle,path,polygon,rect:not(.labelhit)){opacity:.6}'+
 '#network:not([data-legend-preview]) .node.r2dim .nlabel{fill-opacity:.6}</style>');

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
  el.style.opacity=k>=3?.6:k>=2?.3:.09;
  el.setAttribute('stroke-width',(k>=3?Math.max(2.2,1.1/scale):k>=2?Math.max(1.6,.6/scale):Math.max(1,.3/scale)).toFixed(2));
 }
};

// 3: captions sit outside their ellipse, on the side facing away from the map centre, never nearer to another
// cluster than to their own; the overview frame reserves room for them.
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
function r2DrawOverview(holder,regions){
 const scale=physicalScale(),size=Math.max(15,11.7/scale),dy=size*1.12,view=svg.viewBox.baseVal,gap=4/scale;
 const key=['o',lastGeometry,Math.round(size*5),...[view.x,view.y,view.width,view.height].map(x=>Math.round(x*scale)),...regions.map(c=>[c.key,c.x,c.y,c.rx,c.ry].join('/'))].join('|');
 if(key===clusterDrawKey)return;
 clusterDrawKey=key;
 const obstacles=r2Obstacles(),placed=[],n=regions.length||1;
 const gx=regions.reduce((s,c)=>s+c.x,0)/n,gy=regions.reduce((s,c)=>s+c.y,0)/n;
 const norm=(c,x,y)=>Math.hypot((x-c.x)/c.rx,(y-c.y)/c.ry);
 const adist=(a,b)=>Math.abs(Math.atan2(Math.sin(a-b),Math.cos(a-b)));
 holder.innerHTML=regions.map(c=>{
  const width=Math.max(96/scale,Math.min(2*c.rx*.86,295/scale)),lines=themeLines(c.label,width,size);
  const w=Math.max(...lines.map(l=>themeTextCanvas.measureText(l).width)),h=dy*lines.length;
  const out=regions.length>1&&Math.hypot(c.x-gx,c.y-gy)>1?Math.atan2(c.y-gy,c.x-gx):-Math.PI/2;
  const inFrame=view.width>0&&c.x>=view.x&&c.x<=view.x+view.width&&c.y>=view.y&&c.y<=view.y+view.height;
  const cands=[[c.x-w/2,c.y-c.ry+Math.max(17,3/scale),.5]]; // the page's own slot inside the top of the ellipse
  for(let i=0;i<24;i++){
   const t=i*Math.PI/12,ux=Math.cos(t),uy=Math.sin(t);let nx=ux/c.rx,ny=uy/c.ry;const nl=Math.hypot(nx,ny);nx/=nl;ny/=nl;
   const pref=.3*adist(t,-Math.PI/2)+.7*adist(t,out);
   // touching the ellipse, then farther out in steps of one caption height when the nearer slots are taken
   for(const k of [0,1,2,3,5,8]){const s=Math.abs(nx)*w/2+Math.abs(ny)*h/2+gap+k*(h+gap);cands.push([c.x+c.rx*ux+nx*s-w/2,c.y+c.ry*uy+ny*s-h/2,pref+k*.45])}
  }
  cands.sort((a,b)=>a[2]-b[2]);
  const foreign=b=>{
   const mx=b.x+b.w/2,my=b.y+b.h/2,own=norm(c,mx,my);let cost=0;
   for(const o of regions){if(o===c)continue;if(norm(o,mx,my)<own)cost+=1e14;
    for(const [px,py] of [[b.x,b.y],[b.x+b.w,b.y],[b.x,b.y+b.h],[b.x+b.w,b.y+b.h],[mx,my]])if(norm(o,px,py)<1)cost+=4e3*b.w*b.h}
   return cost};
  const box=r2Pick(cands,w,h,gap,view,inFrame,obstacles,placed,null,foreign);
  return '<g data-region="'+c.key+'" aria-label="'+esc(c.label)+'"><ellipse cx="'+c.x+'" cy="'+c.y+'" rx="'+c.rx+'" ry="'+c.ry+'" fill="'+c.color+'" fill-opacity=".045" stroke="'+c.color+'" stroke-opacity=".62" stroke-width="1.15" vector-effect="non-scaling-stroke"/>'+
   r2CaptionText(c,lines,box,size,dy)+'</g>';
 }).join('');
}
const r2BaseFit=fitBounds;
fitBounds=function(){
 r2BaseFit();
 if(mapLayoutMode!=='clusters'||S.localMode||!S.fit||!(clusterScope||scene.ids.length===clusterCoordinates.size))return;
 const v=viewport(),asp=v.w/v.h,f=S.fit;let W=f.w;
 for(let i=0;i<3;i++)W=f.w+2*2.6*Math.max(15,11.7*W/v.w)*Math.max(1,asp); // two caption lines on every side
 S.fit={x:f.x,y:f.y,w:W,h:W/asp};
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
 const scale=physicalScale(),size=Math.max(15,11.7/scale),dy=size*1.12,view=svg.viewBox.baseVal,gap=4/scale;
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
  return '<g data-region="'+c.key+'" aria-label="'+esc(c.label)+'"><path d="'+r2WedgePath(c)+'" stroke-linejoin="round" fill="'+c.color+'" fill-opacity=".045" stroke="'+c.color+'" stroke-opacity=".62" stroke-width="1.15" vector-effect="non-scaling-stroke"/>'+
   r2CaptionText(c,lines,box,size,dy)+'</g>';
 }).join('');
 if(settle)settle(holder);
}
const r2BaseDraw=drawClusterRegions;
drawClusterRegions=function(){
 const compact=S.localMode&&S.localCompact;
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
 const size=Math.max(15,11.7/s),lines=themeLines(label,240/s,size);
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
