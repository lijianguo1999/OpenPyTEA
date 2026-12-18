import {Workbook, SpreadsheetFile} from '@oai/artifact-tool';
import fs from 'node:fs/promises';
const book = Workbook.create();
const tables = JSON.parse(await fs.readFile('tables.json','utf8'));
const family='Helvetica Neue';
for(const {name,title,widths,headers,rows,formats} of tables){
 const s=book.worksheets.add(name);
 s.showGridLines=false;
 const n=headers.length;
 const block=(row,col,height,width)=>s.getRangeByIndexes(row-1,col-1,height,width);
 block(1,1,1,1).format.columnWidth=2.83;
 widths.forEach((w,j)=>block(2,2+j,1,1).format.columnWidth=w);
 s.getRange('B2:B3').values=[[title],[name]];
 block(2,2,1,n).format.borders={bottom:{style:'thin',color:'#91B6C6'}};
 block(2,2,1,n).format.rowHeight=22;
 s.getRange('B2').format.font={name:family,size:14,bold:true,color:'#233B50'};
 s.getRange('B3').format.font={name:family,size:10,color:'#336B87'};
 const head=block(5,2,1,n);
 head.values=[headers];
 head.format={fill:'#233B50',font:{name:family,size:10,bold:true,color:'#FFFFFF'},horizontalAlignment:'center',verticalAlignment:'center',rowHeight:14};
 for(let j=0;j<rows.length;j+=1000){
   const data=rows.slice(j,j+1000);
   block(6+j,2,data.length,n).values=data;
 }
 const body=block(6,2,rows.length,n);
 body.format.font={name:family,size:10,color:'#233B50'};
 body.format.verticalAlignment='center';
 body.format.rowHeight=14;
 formats.forEach((f,i)=>{if(f){const c=block(6,2+i,rows.length,1);c.setNumberFormat(f);c.format.horizontalAlignment='right';}});
 if(name!=='概览'){
   s.freezePanes.freezeRows(5);
   s.freezePanes.freezeColumns(2);
 }
}
book.recalculate();
for(const {name} of tables){
 const blob=await book.render({sheetName:name,range:'A1:I10',scale:1,format:'png'});
 await fs.writeFile(name+'.png',new Uint8Array(await blob.arrayBuffer()));
}
console.log((await book.inspect({kind:'region',sheetId:'概览',range:'B5:G8',maxChars:400})).ndjson);
const out=await SpreadsheetFile.exportXlsx(book);
await out.save('prices.xlsx');
