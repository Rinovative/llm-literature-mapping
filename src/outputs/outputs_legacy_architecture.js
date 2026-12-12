/* Architecture stage script (embedded by outputs_legacy_architecture.py before the stage picker is built, inside the
   main script): the question and the «Wichtig, wenn …» line of a document stage in its detail row, the stage hint on
   the picker, the layout of the stage figures, and the toolbar dropdowns above the stage controls. */
document.head.insertAdjacentHTML('beforeend','<style>#panel .toolbar{position:relative;z-index:30}'+
 '.archDetailRow:has(svg.archFigure){display:block}'+
 '.funcFigure svg.archFigure{width:min(100%,780px);height:auto;max-height:none;margin:6px 0 4px;font-family:inherit}'+
 '.archDetailRow:has(svg.archFigure) p{margin:.5em 0 0;max-width:60em}'+
 '.archStageQuestion{font-weight:650}'+
 '.archStageImportant{border-left:3px solid var(--arch-new);padding-left:8px;color:var(--ink)}</style>');

// The stage presets are the objects of archStageConfig.stages; the extra preset 'all' is not one of them.
function archDocStage(preset){
 return archStageConfig.stages.includes(preset)&&(preset.question||preset.important_when)?preset:null;
}

// The detail row of a matching stage starts with its question and ends with its «Wichtig, wenn …» line. The original
// returns early when nothing changed, so existing lines are reused instead of added again.
const archDocBaseSummary=renderArchStageSummary;
renderArchStageSummary=function(preset,matching){
 archDocBaseSummary(preset,matching);
 const stage=matching&&archDocStage(preset);
 const rows=stage?document.querySelectorAll('#archStageDetailsBody .archDetailRow'):[];
 if(rows.length!==1)return;
 const row=rows[0];
 for(const [name,text,first] of [['archStageQuestion',stage.question,true],['archStageImportant',stage.important_when,false]]){
  let line=row.querySelector(':scope>p.'+name);
  if(!text){line?.remove();continue;}
  if(!line){line=document.createElement('p');line.className=name;}
  line.textContent=text;
  if(first)row.prepend(line);else row.append(line);
 }
};

// The picker of a document stage carries its description and its «Wichtig, wenn …» line as hint.
const archDocBaseControls=updateArchStageControls;
updateArchStageControls=function(note=''){
 archDocBaseControls(note);
 const picker=document.getElementById('archStageSelect');
 const stage=archStageConfig.stages.find(s=>s.id===picker.value);
 if(stage)picker.title=stage.description+(stage.important_when?'\n\n'+stage.important_when:'');
};
