(function(){
  "use strict";
  var data={};
  try{data=JSON.parse(document.getElementById("analysis-data").textContent||"{}");}catch(error){data={};}
  var charts=[];
  function toast(message){var node=document.getElementById("toast");if(!node){return;}node.textContent=message;node.hidden=false;window.setTimeout(function(){node.hidden=true;},2400);}
  function scrollTo(id){var node=document.getElementById(id);if(node){var parent=node.closest("details");while(parent){parent.open=true;parent=parent.parentElement&&parent.parentElement.closest("details");}node.scrollIntoView({behavior:"auto",block:"start"});}}
  function activateModule(name,target){
    document.querySelectorAll(".module").forEach(function(node){node.hidden=node.dataset.module!==name;});
    document.querySelectorAll(".tab[data-module]").forEach(function(node){var active=node.dataset.module===name;node.classList.toggle("active",active);node.setAttribute("aria-selected",String(active));});
    document.getElementById("module-nav").classList.remove("open");
    document.getElementById("nav-toggle").setAttribute("aria-expanded","false");
    if(target){var targetNode=document.getElementById(target);if(targetNode&&targetNode.classList.contains("fraud-scan-card")){activateRiskTab("fraud");var scanButton=targetNode.querySelector("[data-scan-toggle]");if(scanButton&&scanButton.getAttribute("aria-expanded")!=="true"){scanButton.click();}document.querySelectorAll("[data-scan-filter]").forEach(function(x){x.classList.toggle("active",x.dataset.scanFilter==="all");});document.querySelectorAll(".fraud-scan-card[data-scan-status]").forEach(function(card){card.hidden=false;});}else if(targetNode&&targetNode.classList.contains("risk-entry")){var riskButton=targetNode.querySelector("[data-risk-toggle]");if(riskButton&&riskButton.getAttribute("aria-expanded")!=="true"){riskButton.click();}var riskDimension=targetNode.closest(".risk-dimension");if(riskDimension)riskDimension.open=true;}else if(targetNode&&targetNode.tagName==="DETAILS"){targetNode.open=true;}}
    window.setTimeout(function(){charts.forEach(function(chart){chart.resize();});if(name==="indicators"){renderMetric();renderFlow();}if(name==="risk"&&target&&document.getElementById(target)&&document.getElementById(target).classList.contains("risk-entry")){activateRiskTab("map",target);}if(target){scrollTo(target);}else{scrollTo("module-"+name);}},60);
  }
  document.querySelectorAll("[data-module]").forEach(function(node){if(node.classList.contains("tab")){node.addEventListener("click",function(){activateModule(node.dataset.module);});}});
  document.querySelectorAll("[data-go-module]").forEach(function(node){node.addEventListener("click",function(event){event.preventDefault();if(node.dataset.riskTabTarget){activateRiskTab(node.dataset.riskTabTarget);}activateModule(node.dataset.goModule,node.dataset.target||"");});});
  document.querySelectorAll("[data-expand-target]").forEach(function(button){button.addEventListener("click",function(){
    var target=document.getElementById(button.dataset.expandTarget);if(!target){return;}var open=target.hidden;target.hidden=!open;button.textContent=open?(button.dataset.collapseLabel||"收起"):(button.dataset.expandLabel||"展开");button.setAttribute("aria-expanded",String(open));
  });});
  var toggle=document.getElementById("nav-toggle");
  if(toggle){toggle.addEventListener("click",function(){var nav=document.getElementById("module-nav");var open=nav.classList.toggle("open");toggle.setAttribute("aria-expanded",String(open));});}
  function activateRiskTab(tab,target){
    document.querySelectorAll("[data-risk-tab]").forEach(function(button){var active=button.dataset.riskTab===tab;button.classList.toggle("active",active);button.setAttribute("aria-selected",String(active));});
    document.querySelectorAll("[data-risk-panel]").forEach(function(panel){panel.hidden=panel.dataset.riskPanel!==tab;});
    if(tab==="map"&&target){filterRisks("all");}
  }
  document.querySelectorAll("[data-risk-tab]").forEach(function(button){button.addEventListener("click",function(){activateRiskTab(button.dataset.riskTab);});});
  function filterRisks(filter){
    document.querySelectorAll("[data-risk-filter]").forEach(function(x){var active=x.dataset.riskFilter===filter;x.classList.toggle("active",active);x.setAttribute("aria-pressed",String(active));});
    document.querySelectorAll("[data-risk-filter-status]").forEach(function(item){item.hidden=filter!=="all"&&item.dataset.riskFilterStatus!==filter;});
  }
  document.querySelectorAll("[data-risk-filter]").forEach(function(button){button.addEventListener("click",function(){filterRisks(button.dataset.riskFilter);});});
  document.querySelectorAll("[data-risk-toggle]").forEach(function(button){
    function toggleRisk(){var panel=document.getElementById(button.getAttribute("aria-controls"));if(!panel){return;}var open=button.getAttribute("aria-expanded")!=="true";button.setAttribute("aria-expanded",String(open));panel.hidden=!open;button.closest(".risk-entry").classList.toggle("is-open",open);}
    button.addEventListener("click",toggleRisk);button.addEventListener("keydown",function(event){if(event.key==="Enter"||event.key===" "){event.preventDefault();toggleRisk();}});
  });
  document.querySelectorAll(".risk-entry.identified [data-risk-toggle]").forEach(function(button){button.closest(".risk-entry").classList.add("is-open");});
  document.querySelectorAll("[data-scan-toggle]").forEach(function(button){
    function toggleScan(){var panel=document.getElementById(button.getAttribute("aria-controls"));if(!panel){return;}var open=button.getAttribute("aria-expanded")!=="true";button.setAttribute("aria-expanded",String(open));panel.hidden=!open;button.closest(".fraud-scan-card").classList.toggle("is-open",open);}
    button.addEventListener("click",toggleScan);button.addEventListener("keydown",function(event){if(event.key==="Enter"||event.key===" "){event.preventDefault();toggleScan();}});
  });
  document.querySelectorAll(".fraud-scan-card.attention [data-scan-toggle]").forEach(function(button){button.closest(".fraud-scan-card").classList.add("is-open");});
  document.querySelectorAll("[data-scan-filter]").forEach(function(button){button.addEventListener("click",function(){
    var status=button.dataset.scanFilter;document.querySelectorAll("[data-scan-filter]").forEach(function(x){x.classList.toggle("active",x===button);});document.querySelectorAll(".fraud-scan-card[data-scan-status]").forEach(function(card){card.hidden=status!=="all"&&card.dataset.scanStatus!==status;});
  });});
  function filterMaterials(filter){
    document.querySelectorAll("[data-material-filter]").forEach(function(x){var active=x.dataset.materialFilter===filter;x.classList.toggle("active",active);x.setAttribute("aria-selected",String(active));});
    document.querySelectorAll("[data-material-panel]").forEach(function(panel){panel.hidden=panel.dataset.materialPanel!==filter;});
  }
  document.querySelectorAll("[data-material-filter]").forEach(function(button){button.addEventListener("click",function(){filterMaterials(button.dataset.materialFilter);});});
  filterMaterials("outstanding");
  function textFrom(selector){return Array.from(document.querySelectorAll(selector)).map(function(node){return node.innerText.trim();}).filter(Boolean).join("\n\n");}
  function copyText(selector){var text=textFrom(selector);if(!text){toast("当前没有可复制内容");return;}if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(text).then(function(){toast("已复制完整清单");}).catch(function(){fallbackCopy(text);});}else{fallbackCopy(text);}}
  function fallbackCopy(text){var area=document.createElement("textarea");area.value=text;document.body.appendChild(area);area.select();try{document.execCommand("copy");toast("已复制完整清单");}catch(error){toast("复制失败，请展开后手动复制");}area.remove();}
  document.querySelectorAll("[data-copy]").forEach(function(button){button.addEventListener("click",function(){copyText(button.dataset.copy);});});
  function csvCell(value){return '"'+String(value===undefined||value===null?"":value).replace(/"/g,'""')+'"';}
  function exportExcel(){
    var rows=[["企业","期间","原始字段","标准字段","标准化值","单位","范围","来源位置"]];
    (data.records||[]).forEach(function(r){rows.push([name||"",r.period||"",r.original_label||"",r.field||"",r.value===undefined?"":r.value,r.unit||"",r.scope||"",r.source_location||""]);});
    var csv="﻿"+rows.map(function(row){return row.map(csvCell).join(",");}).join("\r\n");
    var blob=new Blob([csv],{type:"application/vnd.ms-excel;charset=utf-8"}),url=URL.createObjectURL(blob),a=document.createElement("a");
    a.href=url;a.download="营销前三表指标.csv";a.click();URL.revokeObjectURL(url);toast("已导出三表数据；正式多表附件请使用随附XLSX");
  }
  var excel=document.getElementById("export-excel");if(excel){excel.addEventListener("click",exportExcel);}
  document.querySelectorAll("[data-export-questions]").forEach(function(button){button.addEventListener("click",function(){
    var text=textFrom(button.dataset.exportQuestions),blob=new Blob([text],{type:"text/plain;charset=utf-8"}),url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download="首访核查清单.txt";a.click();URL.revokeObjectURL(url);toast("已导出首访清单");
  });});
  var print=document.getElementById("print-report");if(print){print.addEventListener("click",function(){window.print();});}
  function makeChart(id,option){var node=document.getElementById(id);if(!node||!option){return;}if(typeof echarts==="undefined"){node.hidden=true;var empty=document.getElementById(id.replace(/-[^-]+$/,"-empty"));if(empty){empty.hidden=false;}return;}var chart=echarts.init(node);chart.setOption(option);charts.push(chart);}
  function sankey(id,graph,emptyId){var node=document.getElementById(id),empty=document.getElementById(emptyId);if(!node){return;}if(!graph||!graph.nodes||!graph.links||!graph.nodes.length||!graph.links.length){node.hidden=true;if(empty){empty.hidden=false;}return;}makeChart(id,{tooltip:{trigger:"item"},series:[{type:"sankey",data:graph.nodes,links:graph.links,emphasis:{focus:"adjacency"},lineStyle:{color:"gradient",curveness:0.5},label:{fontSize:12}}]});}
  function escapeHtml(value){return String(value===undefined||value===null?"":value).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];});}
  function formatAmount(value,unit){if(value===null||value===undefined){return "不可计算";}var amount=Number(value);if(Math.abs(amount)<.005&&amount!==0){return "约0.00（原值尾差）"+(unit?" "+unit:"");}return amount.toLocaleString("zh-CN",{minimumFractionDigits:0,maximumFractionDigits:2})+" "+(unit||"");}
  function formatMetric(value,unit){if(value===null||value===undefined){return "不可计算";}if(unit==="ratio"){return (Number(value)*100).toFixed(2)+"%";}return formatAmount(value,unit);}
  var catalog=data.metric_catalog||[],activeMetric=catalog.length?(catalog[0].id||catalog[0].key||""):"",metricView="chart",metricChart=null,periodMode="quarter",reportFilter="all";
  (function(){
    var hasQuarter=catalog.some(function(m){return m.period_series&&Object.keys(m.period_series).some(function(k){return m.period_series[k].mode==="quarter"&&typeof m.period_series[k].value==="number"&&isFinite(m.period_series[k].value);});});
    if(!hasQuarter){
      periodMode="report";
      document.querySelectorAll("[data-period-mode]").forEach(function(b){b.classList.toggle("active",b.dataset.periodMode===periodMode);});
    }
  })();
  function metricSeries(metric){
    if(metric.period_series){return Object.keys(metric.period_series).map(function(k){return metric.period_series[k];}).filter(function(x){var quarter={annual:4,q3:3,q2:2,q1:1}[reportFilter];return x.mode===periodMode&&(periodMode==="quarter"||reportFilter==="all"||String(x.quarter)===String(quarter));}).sort(function(a,b){return a.period.localeCompare(b.period);});}
    return metric.values||[];
  }
  function metricTable(metric,series){return '<div class="table-wrap"><table><thead><tr><th>报告期</th><th>口径</th><th>数值</th><th>类型</th></tr></thead><tbody>'+series.map(function(x){return '<tr><td>'+escapeHtml(x.period)+'</td><td>'+escapeHtml(x.basis||metric.period_type_label||"实际期间")+'</td><td>'+formatMetric(x.value,metric.unit)+'</td><td>'+escapeHtml(x.value_origin==="derived"?"计算／加总值":x.value_origin==="original"?"原始值":"不可计算")+'</td></tr>';}).join("")+'</tbody></table></div>';}
  function hasValue(x){return x&&typeof x.value==="number"&&isFinite(x.value);}
  function yearGroups(series){
    var groups={};series.forEach(function(x){var year=String(x.year);if(!groups[year]){groups[year]={year:year,quarters:{}};}groups[year].quarters[x.quarter]=x;});
    return Object.keys(groups).sort().map(function(year){return groups[year];}).filter(function(g){return Object.keys(g.quarters).some(function(q){return hasValue(g.quarters[q]);});});
  }
  function latestPoint(group){for(var q=4;q>=1;q--){if(hasValue(group.quarters[q])){return group.quarters[q];}}return null;}
  function growthValue(point,prior){return hasValue(point)&&hasValue(prior)&&prior.value!==0?point.value/prior.value-1:null;}
  function metricOption(metric,series){
    var amount=metric.unit!=="ratio",quarterMode=periodMode==="quarter",groups=yearGroups(series),years=groups.map(function(g){return g.year;}),colors=["#2563eb","#4f83f3","#86adf7","#b8d3ff"],quarterNames=["一季度","二季度","三季度","四季度"],byYear={};groups.forEach(function(g){byYear[g.year]=g;});
    var option={animation:false,tooltip:{trigger:"axis",backgroundColor:"#fff",borderColor:"#e2e8f0",textStyle:{color:"#1c2c48",fontSize:14},axisPointer:{type:"shadow"},formatter:function(params){
      var year=params.length?String(params[0].axisValue):"",group=byYear[year],lines=["<b>"+year+"</b>"];if(!group){return year;}
      if(quarterMode){for(var q=1;q<=4;q++){var point=group.quarters[q];if(hasValue(point)){lines.push(quarterNames[q-1]+"（"+escapeHtml(point.period)+"）："+formatMetric(point.value,metric.unit));}}var current=latestPoint(group),priorGroup=byYear[String(Number(year)-1)],prior=priorGroup&&priorGroup.quarters[current?current.quarter:0],growth=growthValue(current,prior);if(growth!==null){lines.push("同比（"+current.report_kind+"对上年同季度）："+(growth*100).toFixed(2)+"%");}}
      else{var point=params.length?params[0].data:null;if(point&&point.point){lines.push(escapeHtml(point.point.report_kind)+"（"+escapeHtml(point.point.period)+"）："+formatMetric(point.value,metric.unit));}var previous=byYear[String(Number(year)-1)];var priorPoint=previous&&latestPoint(previous);if(point&&point.point&&reportFilter!=="all"&&priorPoint){var pg=growthValue(point.point,priorPoint);if(pg!==null){lines.push("同比："+(pg*100).toFixed(2)+"%");}}}return lines.join("<br>");
    }},legend:{top:0,type:"scroll",textStyle:{color:"#64748b",fontSize:12},data:quarterMode?quarterNames.concat(["同比"]):[metric.name,"同比"]},grid:{left:amount?75:62,right:62,top:55,bottom:40,containLabel:false},xAxis:{type:"category",data:years,axisTick:{alignWithLabel:true},axisLine:{lineStyle:{color:"#e2e8f0"}},axisLabel:{interval:0,fontSize:12,color:"#68778e"}},yAxis:[{type:"value",name:amount?metric.display_unit:"%",nameTextStyle:{color:"#68778e"},axisLabel:Object.assign({color:"#68778e",fontSize:12},amount?{}:{formatter:function(v){return (v*100).toFixed(0)+"%";}}),splitLine:{lineStyle:{color:"#e9eef5",type:"dashed"}}},{type:"value",name:"同比",nameTextStyle:{color:"#68778e"},axisLabel:{color:"#68778e",fontSize:12,formatter:function(v){return (v*100).toFixed(0)+"%";}},splitLine:{show:false}}],series:[]};
    if(quarterMode){
      for(var q=1;q<=4;q++){option.series.push({name:quarterNames[q-1],type:"bar",barMaxWidth:42,barGap:"12%",barCategoryGap:"32%",itemStyle:{color:colors[q-1],borderRadius:[4,4,0,0]},data:groups.map(function(g){var point=g.quarters[q];return hasValue(point)?{value:point.value,target:point.target||"statement-is",point:point}:null;})});}
      option.series.push({name:"同比",type:"line",yAxisIndex:1,connectNulls:false,symbol:"circle",symbolSize:8,lineStyle:{width:2,color:"#d89b24"},itemStyle:{color:"#d89b24"},data:groups.map(function(g){var point=latestPoint(g),prior=byYear[String(Number(g.year)-1)];return point&&prior?growthValue(point,prior.quarters[point.quarter]):null;})});
    }else{
      var reportPoints=groups.map(function(g){var candidates=Object.keys(g.quarters).map(function(q){return g.quarters[q];}).filter(function(x){return reportFilter==="all"||x.quarter===({annual:4,q3:3,q2:2,q1:1}[reportFilter]);}).sort(function(a,b){return a.quarter-b.quarter;});var point=candidates.filter(hasValue).pop();return point?{group:g,point:point}:null;}).filter(Boolean);
      option.xAxis.data=reportPoints.map(function(x){return x.group.year;});var reportYears={};reportPoints.forEach(function(x){reportYears[x.group.year]=x.point;});
      option.series.push({name:metric.name,type:"bar",barMaxWidth:48,itemStyle:{color:"#3982fa",borderRadius:[5,5,0,0]},data:reportPoints.map(function(x){return {value:x.point.value,target:x.point.target||"statement-is",point:x.point};})});
      option.series.push({name:"同比",type:"line",yAxisIndex:1,connectNulls:false,itemStyle:{color:"#d89b24"},data:reportPoints.map(function(x){return growthValue(x.point,reportYears[String(Number(x.group.year)-1)]);})});
      option.tooltip.formatter=function(params){var point=params.length&&params[0].data?params[0].data.point:null;if(!point){return "";}var lines=["<b>"+point.year+" "+point.report_kind+"</b>",metric.name+"（"+escapeHtml(point.period)+"）："+formatMetric(point.value,metric.unit)],prior=reportYears[String(Number(point.year)-1)],growth=growthValue(point,prior);if(growth!==null){lines.push("同比："+(growth*100).toFixed(2)+"%");}return lines.join("<br>");};
    }
    return option;
  }
  function renderMetric(){
    var metric=catalog.filter(function(x){return x.id===activeMetric;})[0];if(!metric){return;}
    document.querySelectorAll("[data-metric]").forEach(function(button){button.classList.toggle("active",button.dataset.metric===activeMetric);});
    document.getElementById("metric-focus-title").textContent=metric.name+"（"+metric.display_unit+"）";
    var series=metricSeries(metric);
    var filterNode=document.getElementById("metric-report-filter");filterNode.value=reportFilter;filterNode.disabled=periodMode==="quarter";filterNode.parentNode.classList.toggle("disabled",periodMode==="quarter");
    document.getElementById("metric-period-type").textContent=periodMode==="quarter"?"单季度｜x轴为年份，每年Q1—Q4组合柱":"累计报告期｜"+({all:"全部",annual:"年报",q3:"三季报",q2:"中报",q1:"一季报"}[reportFilter]);
    document.getElementById("metric-scope").textContent=(metric.scope_text||"")+" "+(periodMode==="quarter"?"每个年份内部按季度分组；同比按当年最新实际季度对上年同季度，最新年不补Q4。":"每年展示所选累计报告期；全部视图展示每年最新实际累计期，不将不完整年度标为年报。");
    document.getElementById("metric-reading").textContent=metric.reading||"无额外解读。";
    document.getElementById("metric-detail").innerHTML=metricTable(metric,series);
    var chartNode=document.getElementById("metric-chart"),empty=document.getElementById("metric-empty");
    chartNode.hidden=metricView!=="chart";empty.hidden=true;
    document.querySelectorAll("[data-metric-view]").forEach(function(x){x.classList.toggle("active",x.dataset.metricView===metricView);});
    if(metricView!=="chart"){return;}
    var valid=series.filter(function(x){return typeof x.value==="number"&&isFinite(x.value);});
    chartNode.hidden=false;
    if(!valid.length){chartNode.hidden=true;empty.textContent="当前指标在该期间筛选下无实际数据，保留不可计算，不补零。";empty.hidden=false;return;}
    if(typeof echarts==="undefined"){chartNode.hidden=true;empty.textContent="图形库不可用，已保留下方精确明细。";empty.hidden=false;return;}
    if(metricChart){var chartIndex=charts.indexOf(metricChart);if(chartIndex>=0){charts.splice(chartIndex,1);}metricChart.dispose();metricChart=null;}
    metricChart=echarts.init(chartNode);metricChart.setOption(metricOption(metric,series),true);charts.push(metricChart);  }
  var selector=document.getElementById("metric-selector");if(selector){selector.innerHTML=catalog.map(function(x){return '<button data-metric="'+escapeHtml(x.id)+'">'+escapeHtml(x.name)+'</button>';}).join("");document.querySelectorAll("[data-metric]").forEach(function(button){button.addEventListener("click",function(){activeMetric=button.dataset.metric;renderMetric();});});}
  document.querySelectorAll("[data-metric-view]").forEach(function(button){button.addEventListener("click",function(){metricView=button.dataset.metricView;renderMetric();});});
  document.querySelectorAll("[data-period-mode]").forEach(function(button){button.addEventListener("click",function(){periodMode=button.dataset.periodMode;document.querySelectorAll("[data-period-mode]").forEach(function(x){x.classList.toggle("active",x===button);});renderMetric();});});
  var reportFilterNode=document.getElementById("metric-report-filter");if(reportFilterNode){reportFilterNode.addEventListener("change",function(){reportFilter=reportFilterNode.value;renderMetric();});}
  if(catalog.length){renderMetric();}else{var empty=document.getElementById("metric-empty");if(empty){empty.hidden=false;}}
  var flows=data.flow_by_period||{},flowPeriods=data.flow_period_order||Object.keys(flows),flowIndex=flowPeriods.length-1,flowType="profit",flowChart=null;
  function hasFlow(period,type){var f=period&&flows[period]&&flows[period][type];return !!(f&&f.graph&&f.graph.nodes&&f.graph.nodes.length);}
  function latestFlow(type){for(var i=flowPeriods.length-1;i>=0;i--){if(hasFlow(flowPeriods[i],type)){return i;}}return flowPeriods.length-1;}
  flowIndex=latestFlow(flowType);
  if(!hasFlow(flowPeriods[flowIndex],flowType)&&flowPeriods.some(function(p){return hasFlow(p,"cash");})){flowType="cash";flowIndex=latestFlow(flowType);}
  function flowColor(name){
    if(/营业收入|毛利|营业利润|利润总额|净利润|归母净利润|期初现金|现金净增加|期末现金/.test(name)){return {node:/营业收入|归母净利润|期初现金|期末现金/.test(name)?"#2563eb":"#3b82f6",link:"#3b82f6"};}
    if(/成本|流出|净减少|营业外|所得税|少数股东/.test(name)){return {node:"#90a9c8",link:"#90a9c8"};}
    return {node:"#c69b61",link:"#d6ac72"};
  }
  function flowNameLines(name){
    var text=String(name||"");
    if(text.indexOf("／")>=0){var parts=text.split("／");return [parts[0]+"／",parts.slice(1).join("／")];}
    if(text.length>13){return [text.slice(0,12),text.slice(12)];}
    return [text];
  }
  function renderFlowSvg(graph,container){
    var sourceNodes=graph.nodes||[],links=graph.links||[];
    if(!sourceNodes.length||!links.length){return false;}
    var byName={},depth={},incoming={},outgoing={},positions={};
    sourceNodes.forEach(function(n){byName[n.name]=n;incoming[n.name]=0;outgoing[n.name]=0;});
    links.forEach(function(l){incoming[l.target]=(incoming[l.target]||0)+Number(l.value);outgoing[l.source]=(outgoing[l.source]||0)+Number(l.value);});
    function getDepth(name,stack){
      if(depth[name]!==undefined){return depth[name];}
      if(stack[name]){return 0;}
      stack[name]=true;
      var parents=links.filter(function(l){return l.target===name;});
      var result=parents.length?Math.max.apply(null,parents.map(function(l){return getDepth(l.source,stack);}))+1:0;
      delete stack[name];depth[name]=result;return result;
    }
    sourceNodes.forEach(function(n){getDepth(n.name,{});});
    if(sourceNodes.some(function(n){return n.name==="投资净额";})){depth["期初现金"]=0;depth["经营净额"]=0;depth["筹资净额"]=0;depth["投资净额"]=1;depth["汇率影响"]=1;depth["现金净增加"]=2;depth["期末现金"]=3;depth["投资净减少"]=3;}
    if(sourceNodes.some(function(n){return n.name==="营业利润";})){
      var profitDepth={"营业收入":0,"营业成本":0,"毛利":1,"税金及期间费用":1,"减值损失／转回净额":1,"其他经营净收益":1,"其他营业损益／勾稽差额":1,"营业利润":2,"营业外净收支":3,"利润总额":4,"所得税费用":4,"税后勾稽差额":4,"净利润":5};
      Object.keys(profitDepth).forEach(function(name){if(byName[name])depth[name]=profitDepth[name];});
    }
    var maxDepth=Math.max.apply(null,sourceNodes.map(function(n){return depth[n.name];}));
    sourceNodes.forEach(function(n){if(!incoming[n.name]&&!outgoing[n.name]){depth[n.name]=maxDepth;}});
    var width=1120,height=Math.max(640,maxDepth*24+640),left=36,right=36,top=76,bottom=62,plotHeight=height-top-bottom;
    var groups=[];for(var d=0;d<=maxDepth;d++){groups[d]=sourceNodes.filter(function(n){return depth[n.name]===d;});}
    var totals=groups.map(function(group){return group.reduce(function(sum,n){return sum+Math.max(Math.abs(Number(n.value)||0),incoming[n.name]||0,outgoing[n.name]||0);},0);});
    var maxTotal=Math.max.apply(null,totals.concat([1])),maxCount=Math.max.apply(null,groups.map(function(g){return g.length;}).concat([1]));
    var gap=70,scale=Math.max(0.01,(plotHeight-(maxCount-1)*gap)/maxTotal),step=maxDepth?(width-left-right)/maxDepth:0;
    groups.forEach(function(group,d){
      var groupHeight=totals[d]*scale+Math.max(0,group.length-1)*gap,y=top+(plotHeight-groupHeight)/2;
      group.forEach(function(n){
        var amount=Math.max(Math.abs(Number(n.value)||0),incoming[n.name]||0,outgoing[n.name]||0),h=Math.max(3,amount*scale);
        positions[n.name]={x:left+d*step,y:y,h:h,depth:d,outCursor:y,inCursor:y};y+=h+gap;
      });
    });
    var defs=[],paths=[],rects=[],labels=[];
    links.forEach(function(l,index){
      var a=positions[l.source],b=positions[l.target];if(!a||!b){return;}
      var w=Math.max(1,Number(l.value)*scale),x1=a.x+10,x2=b.x,y1=a.outCursor+w/2,y2=b.inCursor+w/2;
      a.outCursor+=w;b.inCursor+=w;
      var color=flowColor(l.target).link,id="flow-gradient-"+index,dx=(x2-x1)*0.38;
      defs.push('<linearGradient id="'+id+'" x1="0%" y1="0%" x2="100%" y2="0%"><stop offset="0%" stop-color="'+color+'" stop-opacity=".13"/><stop offset="100%" stop-color="'+color+'" stop-opacity=".38"/></linearGradient>');
      var path="M "+x1+" "+(y1-w/2)+" C "+(x1+dx)+" "+(y1-w/2)+" "+(x2-dx)+" "+(y2-w/2)+" "+x2+" "+(y2-w/2)+" L "+x2+" "+(y2+w/2)+" C "+(x2-dx)+" "+(y2+w/2)+" "+(x1+dx)+" "+(y1+w/2)+" "+x1+" "+(y1+w/2)+" Z";
      paths.push('<path class="flow-link" tabindex="0" data-flow-link="'+index+'" data-source="'+escapeHtml(l.source)+'" data-flow-target="'+escapeHtml(l.target)+'" data-value="'+Number(l.value)+'" d="'+path+'" fill="url(#'+id+')" aria-label="'+escapeHtml(l.source+"到"+l.target+"，"+formatAmount(l.raw_value===undefined?l.value:l.raw_value,"亿元"))+'"><title>'+escapeHtml(l.source+" → "+l.target+"："+formatAmount(l.raw_value===undefined?l.value:l.raw_value,"亿元"))+'</title></path>');
    });
    sourceNodes.forEach(function(n){
      var p=positions[n.name],colors=flowColor(n.name),last=p.depth===maxDepth,lines=flowNameLines(n.name),labelHeight=lines.length*20+29,labelY=Math.max(16,p.y-labelHeight),labelX=last?p.x+5:p.x-5,anchor=last?"end":"start";
      rects.push('<rect class="flow-node" tabindex="0" data-flow-node="'+escapeHtml(n.name)+'" data-value="'+Number(n.value)+'" data-target-id="'+escapeHtml(n.target||"")+'" x="'+p.x+'" y="'+p.y+'" width="10" height="'+p.h+'" rx="3" fill="'+colors.node+'" aria-label="'+escapeHtml(n.name+"，"+formatAmount(n.raw_value===undefined?n.value:n.raw_value,"亿元"))+'"><title>'+escapeHtml(n.name+"："+formatAmount(n.raw_value===undefined?n.value:n.raw_value,"亿元"))+'</title></rect>');
      labels.push('<text class="flow-label" x="'+labelX+'" y="'+labelY+'" text-anchor="'+anchor+'">'+lines.map(function(line,i){return '<tspan class="flow-label-name" x="'+labelX+'" dy="'+(i?20:0)+'">'+escapeHtml(line)+'</tspan>';}).join("")+'<tspan class="flow-label-value" x="'+labelX+'" dy="27">'+escapeHtml(formatAmount(n.raw_value===undefined?n.value:n.raw_value,"亿元"))+'</tspan></text>');
    });
    container.classList.add("flow-svg-host");container.style.height="auto";container.style.minWidth="0";
    container.innerHTML='<svg class="flow-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '+width+' '+height+'" width="'+width+'" height="'+height+'" role="img" aria-label="收支流向图，全部节点金额见下方明细"><defs>'+defs.join("")+'</defs>'+paths.join("")+rects.join("")+labels.join("")+'</svg>';
    var tooltip=document.getElementById("flow-hover-tooltip");
    if(!tooltip){tooltip=document.createElement("div");tooltip.id="flow-hover-tooltip";tooltip.className="flow-hover-tooltip";tooltip.hidden=true;document.body.appendChild(tooltip);}
    function positionTooltip(event,element){var x=event&&event.clientX?event.clientX:element.getBoundingClientRect().right,y=event&&event.clientY?event.clientY:element.getBoundingClientRect().top;tooltip.style.left=Math.min(window.innerWidth-250,Math.max(10,x+14))+"px";tooltip.style.top=Math.min(window.innerHeight-80,Math.max(10,y+14))+"px";}
    function show(element,event){container.querySelectorAll(".flow-link").forEach(function(x){x.classList.toggle("is-active",x===element);});container.classList.add("has-active-flow");tooltip.textContent=element.getAttribute("aria-label")||"";tooltip.hidden=false;positionTooltip(event,element);}
    function hide(){container.classList.remove("has-active-flow");container.querySelectorAll(".is-active").forEach(function(x){x.classList.remove("is-active");});tooltip.hidden=true;}
    container.querySelectorAll(".flow-link,.flow-node").forEach(function(element){
      element.addEventListener("mouseenter",function(event){show(element,event);});element.addEventListener("mousemove",function(event){positionTooltip(event,element);});element.addEventListener("mouseleave",hide);element.addEventListener("focus",function(event){show(element,event);});element.addEventListener("blur",hide);
    });
    return true;
  }
  function renderFlow(){
    var period=flowPeriods[flowIndex],flow=period&&flows[period]?flows[period][flowType]:null;
    document.querySelectorAll("[data-flow-type]").forEach(function(x){x.classList.toggle("active",x.dataset.flowType===flowType);});
    document.getElementById("flow-period").textContent=period&&flows[period]&&flows[period].label?flows[period].label:(period||"无可用期间");
    document.getElementById("flow-prev").disabled=flowIndex<=0;document.getElementById("flow-next").disabled=flowIndex>=flowPeriods.length-1;
    var empty=document.getElementById("flow-empty"),node=document.getElementById("flow-sankey"),detail=document.getElementById("flow-detail");
    if(flowChart){var oldIndex=charts.indexOf(flowChart);if(oldIndex>=0){charts.splice(oldIndex,1);}flowChart.dispose();flowChart=null;}
    if(!flow||!flow.graph||!flow.graph.nodes||!flow.graph.nodes.length){node.hidden=true;empty.hidden=false;empty.textContent=flow&&flow.reason?flow.reason:"当前期间字段不足，不绘制收支拆解。";document.getElementById("flow-scope").textContent=flow&&flow.scope_text?flow.scope_text:"";document.getElementById("flow-reading").textContent="";detail.innerHTML=flow&&flow.graph&&flow.graph.nodes?'<p class="note">当前仅有节点数据，流向或勾稽不足，暂不绘制桑基图。</p>':"";return;}
    node.hidden=false;empty.hidden=true;document.getElementById("flow-chart-title").textContent=flowType==="profit"?"收入到净利润的流向":"现金净额的流向";document.getElementById("flow-scope").textContent=flow.scope_text||"";document.getElementById("flow-reading").textContent=flow.reading||"";
    detail.innerHTML='<div class="table-wrap"><table><thead><tr><th>节点</th><th>金额（亿元）</th><th>说明</th></tr></thead><tbody>'+flow.graph.nodes.map(function(x){return '<tr><td>'+escapeHtml(x.name)+'</td><td>'+formatAmount(x.raw_value===undefined?x.value:x.raw_value,"亿元")+'</td><td>'+escapeHtml(x.note||"原始或按原表计算")+'</td></tr>';}).join("")+'</tbody></table></div>';
    renderFlowSvg(flow.graph,node);
  }
  document.querySelectorAll("[data-flow-type]").forEach(function(button){button.addEventListener("click",function(){flowType=button.dataset.flowType;if(!hasFlow(flowPeriods[flowIndex],flowType)){flowIndex=latestFlow(flowType);}renderFlow();});});
  var prev=document.getElementById("flow-prev"),next=document.getElementById("flow-next");if(prev){prev.addEventListener("click",function(){if(flowIndex>0){flowIndex--;renderFlow();}});next.addEventListener("click",function(){if(flowIndex<flowPeriods.length-1){flowIndex++;renderFlow();}});}
  if(flowPeriods.length){renderFlow();}else{var empty=document.getElementById("flow-empty");if(empty){empty.hidden=false;}}
  var series=data.chart_series||[];
  makeChart("trend-chart",series.length?{tooltip:{trigger:"axis"},legend:{top:0},grid:{left:55,right:25,top:38,bottom:35},xAxis:{type:"category",data:series.map(function(x){return x.period;})},yAxis:{type:"value",name:"亿元"},series:[{name:"营业收入（原始值）",type:"bar",data:series.map(function(x){return x.revenue===undefined?null:x.revenue;})},{name:"净利润（原始值）",type:"line",connectNulls:false,data:series.map(function(x){return x.net_profit===undefined?null:x.net_profit;})}]}:null);
  window.addEventListener("resize",function(){charts.forEach(function(chart){chart.resize();});});
  window.addEventListener("beforeprint",function(){document.querySelectorAll("details").forEach(function(x){x.open=true;});charts.forEach(function(x){x.resize();});});
})();
