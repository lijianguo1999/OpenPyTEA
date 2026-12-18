// Scientific results exported from paired OpenPyTEA simulations.
import {Workbook, SpreadsheetFile} from '@oai/artifact-tool';
import fs from 'node:fs/promises';
import path from 'node:path';
const folder=process.argv[2];
const read=async file=>JSON.parse(await fs.readFile(path.join(folder,file),'utf8'));
const data=await read('comparison.json');
const paper=await read('paper_uq/paper_uncertainty.json');
const places=data.settings.regions;
const tables=[];
const number='#,##0.00', price='#,##0.000000', percent='0.00%', integer='#,##0';
const items={co2_kg:'二氧化碳',activated_charcoal_norit_kg:'活性炭',electricity_kWh:'工业电力',deionized_water_m3:'去离子水',fixed_capital:'固定资本',fixed_opex:'年固定费用'};
const route=x=>x.route==='GAP'?'GAP':'低温电解';
const scenario=x=>places[x.region].name;
const score=s=>Object.entries(s||{}).map(([k,v])=>k+(v??'?')).join(' ');
const exp={E0:'E0 确定值',E1:'E1 库价',E2:'E2 论文',E3:'E3 迁移及代理',E4:'E4 综合'};
const rows=data.scenarios.flatMap(s=>s.results);
const pairs=data.scenarios.flatMap(s=>s.paired);
const mappings=[];
for(const s of data.scenarios){
  const list=await read(s.region+'_'+data.settings.year+'/mapping.json');
  for(const m of list)mappings.push({...m,region:s.region});
}
const identity=m=>[scenario(m),route(m),items[m.key]];
const audit=paper.map(x=>[route(x),items[x.key],x.matrix,...'RCSB'.split('').map(k=>x.scores[k]),x.cv,x.value,x.unit,x.p05,x.p95]);
const dims=['地区','技术','参数'];
const results=[...rows].sort((a,b)=>b.experiment.localeCompare(a.experiment));
const labels={db:'经济库',paper:'论文',transfer:'迁移及代理'};
const files={
  lcop_comparison:[
    ['成本分布','2024 年制 CO 成本（USD/t CO）','D01 部分地区化。每组 '+data.settings.samples.toLocaleString('en-US')+' 次，种子 '+data.settings.seed+'。资本地区系数为 1，8 项未披露费用未计入。',
    ['地区','技术','实验','平均成本','标准差','P5','P50','P95','区间宽度'],
    results.map(r=>[scenario(r),route(r),exp[r.experiment],r.mean,r.std,r.p05,r.p50,r.p95,null]),
    [12,15,22,16,14,15,15,15,15],{3:number,4:number,5:number,6:number,7:number,8:number},8,i=>'=I'+i+'-G'+i],
    ['配对比较','低温电解减 GAP 的成本差（USD/t CO）','成本差为正时 GAP 成本较低。概率取同一市场条件下的胜出次数占比。',
    ['地区','实验','配对数','GAP 较低次数','持平次数','差值 P5','差值 P50','差值 P95','GAP 较低概率'],
    pairs.map(r=>[scenario(r),exp[r.experiment],r.n,r.gap_wins,r.ties,r.p05,r.p50,r.p95,null]),
    [12,22,13,18,14,14,14,14,20],{2:integer,3:integer,4:integer,5:number,6:number,7:number,8:percent},8,i=>'=IFERROR(E'+i+'/D'+i+',"n.a.")'],
    ['方差来源','三组误差对 E4 方差的贡献','按六种加入顺序平均边际方差贡献，包含乘法交互。解析标准差以 USD/t CO 计。',
    ['地区','技术','数据库价格','论文参数','迁移和代理','合计','解析标准差'],
    data.scenarios.flatMap(s=>Object.entries(s.variance).map(([r,v])=>[scenario(s),route({route:r}),v.shares.db,v.shares.paper,v.shares.transfer,null,v.std])),
    [12,15,18,18,18,15,20],{2:percent,3:percent,4:percent,5:percent,6:number},5,i=>'=SUM(D'+i+':F'+i+')']
  ],
  parameter_mapping:[
    ['目标参数','2024 年经济参数替换与换算','A 采用库价，B 采用库中代理，C 沿用论文并换算。单位为美元计价，差额为目标值减论文原值。',
    [...dims,'类型','单位','论文原值','目标值','差额','基准统计量','库内单元格','选择与限制'],
    mappings.map(x=>[...identity(x),x.kind,x.unit,x.original,x.value,null,x.statistic==='mean'?'均值':'中位数',x.cell||'论文',x.reason]),
    [11,14,16,9,15,23,23,23,16,15,69],{4:null,5:price,6:price,7:price},7,i=>'=H'+i+'-G'+i],
    ['价格来源','数据库价格与汇率','按原币金额乘汇率折算为美元。两条路线共用同一地区的电力和 CO₂ 价格。',
    [...dims,'原币价格','单位','美元/原币','价格档位','位置','来源工作簿'],
    mappings.filter(x=>x.audit).map(x=>[...identity(x),x.audit.original,x.audit.source_unit,x.audit.fx_factor,x.variant||'外部模型',x.sheet+'!'+x.cell,x.source]),
    [11,14,16,16,15,16,45,27,68],{3:price,5:price}],
    ['费用缺口','未进入模拟的费用','D01 经济审计保留以下未披露项目，不能视为实际零消耗。',
    ['技术','类别','状态','论文证据与限制'],data.coverage_gaps.map(x=>[x.route.includes('GAP')?'GAP':'低温电解',x.category,'未量化',x.basis]),
    [15,21,14,105],{}]
  ],
  uncertainty_audit:[
    ['参数区间','2024 年综合情景参数分布','E4 样本统计。年度固定费用包含随资本变化的部分。CV 为标准差除以均值。',
    [...dims,'单位','均值','标准差','P5','P50','P95','CV'],
    mappings.map(x=>[...identity(x),x.unit,x.sample.mean,x.sample.std,x.sample.p05,x.sample.p50,x.sample.p95,null]),
    [11,14,16,15,23,23,23,23,23,13],{4:price,5:price,6:price,7:price,8:price,9:percent},9,i=>'=IFERROR(G'+i+'/F'+i+',"n.a.")'],
    ['论文系谱','D01 论文经济参数的基础不确定性','R 可靠性，C 完整性，S 规格，B 计价边界。直接替换的价格不再传播论文误差。',
    ['技术','参数','矩阵','R','C','S','B','CV','原值','单位','P5','P95'],audit,
    [14,16,13,7,7,7,7,13,21,15,21,21],{7:percent,8:price,10:price,11:price}],
    ['评分依据','论文经济证据的评价理由','根据 D01 提取记录和系谱矩阵评价。模型建议经数值和规则校验，评分仍属工程先验。',
    ['技术','参数','评价理由'],paper.map(x=>[route(x),items[x.key],x.reason]),[14,16,108],{}],
    ['情景评分','代理与迁移误差','问号代表库中未知维度。目标 S 和 B 只追加超出库内现有误差的部分。T 表示时间，G 表示地理。',
    [...dims,'库内评分','目标评分','库内原始未知项','依据'],
    mappings.map(x=>[...identity(x),score(x.db_scores)||'论文',score(x.scores)||'沿用库值',x.unknown||'无',x.reason]),
    [11,14,16,30,19,21,69],{}],
    ['抽样因子','同一地区内共享的随机因子','同一组内相同编号共享标准正态样本。资本关联的固定费用另随资本抽样变化。',
    [...dims,'组别','维度','对数标准差','共享因子编号'],
    mappings.flatMap(x=>x.parts.map(p=>[...identity(x),labels[p.group],p.axis,p.sigma,p.id])),
    [11,14,16,16,12,17,66],{5:price}]
  ]
};
const family='Helvetica Neue';
for(const [file,list] of Object.entries(files)){
  const book=Workbook.create();
  const checks=[];
  for(const [name,title,note,headers,values,widths,formats,formulaCol,formula] of list){
    const s=book.worksheets.add(name);
    const n=headers.length, last=String.fromCharCode(65+n);
    const block=(row,col,h,w)=>s.getRangeByIndexes(row-1,col-1,h,w);
    s.showGridLines=false;
    s.getRange('A1').format.columnWidth=2.83203125;
    widths.forEach((w,j)=>block(2,j+2,1,1).format.columnWidth=w);
    block(2,2,values.length+5,n).format.font={name:family,size:10,color:'#233B50'};
    block(2,2,values.length+5,n).format.verticalAlignment='center';
    s.getRange('B2:B3').values=[[title],[name]];
    block(2,2,1,n).format.borders={bottom:{style:'thin',color:'#91B6C6'}};
    block(2,2,1,n).format.rowHeight=23;
    s.getRange('B2').format.font={name:family,size:14,bold:true,color:'#233B50'};
    s.getRange('B5').values=[[note]];
    s.getRange('B5').format.font={name:family,size:10,italic:true,color:'#336B87'};
    s.getRange('B5').format.rowHeight=21;
    const hdr=block(6,2,1,n);
    hdr.values=[headers];
    hdr.format={fill:'#F2F2F2',font:{name:family,size:10,bold:true,color:'#233B50'},horizontalAlignment:'center',verticalAlignment:'center',rowHeight:14};
    const body=block(7,2,values.length,n);
    body.values=values;
    body.format.rowHeight=14;
    if(formula){
      const cells=block(7,formulaCol+2,values.length,1);
      cells.formulas=values.map((_,i)=>[formula(i+7)]);
      cells.format.font={name:family,size:10,color:'#000000'};
    }
    for(const [j,f] of Object.entries(formats)){
      if(!f)continue;
      const col=block(7,Number(j)+2,values.length,1);
      col.setNumberFormat(f);
      col.format.horizontalAlignment='right';
    }
    for(const [i,line] of values.entries()){
      if(i%2===0)block(7+i,2,1,n).format.fill='#F1F6FA';
      if(line.includes('E4 综合'))block(7+i,2,1,n).format.fill='#D9EBF1';
      const lines=Math.max(...line.map((v,j)=>typeof v==='string'?Math.ceil([...v].reduce((t,c)=>t+(c.charCodeAt(0)>255?2.2:1.1),0)/(widths[j]-2)):1));
      if(lines>1){
        block(7+i,2,1,n).format.wrapText=true;
        block(7+i,2,1,n).format.rowHeight=lines*16;
      }
    }
    if(values.length>12 || n>8){
      s.freezePanes.freezeRows(6);
      s.freezePanes.freezeColumns(3);
    }
    checks.push({name,last,rows:values.length});
  }
  book.recalculate();
  const errors=await book.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!',options:{useRegex:true,maxResults:20}});
  console.log(file,errors.ndjson);
  for(const {name,last,rows} of checks){
    const preview=await book.render({sheetName:name,range:'A1:'+last+Math.min(11,6+rows),format:'png',scale:1});
    await fs.writeFile(name+'.png',new Uint8Array(await preview.arrayBuffer()));
    console.log((await book.inspect({kind:'region',sheetId:name,range:'B6:'+last+'7',maxChars:310})).ndjson);
  }
  const xlsx=await SpreadsheetFile.exportXlsx(book);
  await xlsx.save(file+'.xlsx');
  tables.push({file,checks});
}
await fs.writeFile('tables.json',JSON.stringify(tables));
