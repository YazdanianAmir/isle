// SPDX-License-Identifier: GPL-3.0-or-later
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const file=new URL('../../gnome-extension/src/pages/calendar.js',import.meta.url);
const source=fs.readFileSync(file,'utf8').replace(/^import .*;\n/gm,'').replace('export const CalendarPage','const CalendarPage');
const expanded=fs.readFileSync(new URL('../../gnome-extension/src/expanded.js',import.meta.url),'utf8');
const pageHeight=Number(expanded.match(/^export const PAGE_HEIGHT = (\d+);/m)[1]);
const largeHeight=Number(expanded.match(/^export const LARGE_PAGE_HEIGHT = (\d+);/m)[1]);
class Actor {
    constructor(props={}) {Object.assign(this,props); this.children=[]; this.clutter_text={};}
    add_child(child){this.children.push(child);}
    get_children(){return this.children;}
    destroy_all_children(){this.children=[];}
    set_style_class_name(name){this.style_class=name;}
    connect(){}
}
const ctx={PAGE_HEIGHT:pageHeight,Shell:{util_get_week_start:()=>1},Format:{weekendDays:()=>[0,6]},onUiScale:()=>{},label:(text,style_class,props)=>new Actor({text,style_class,...props}),iconButton:()=>new Actor(),GObject:{TYPE_STRING:0,registerClass:(_meta,klass)=>klass},Page:class{},Clutter:{ActorAlign:{START:1,END:2,CENTER:3,FILL:4},BinLayout:Actor},St:{Widget:Actor,Button:Actor,BoxLayout:Actor},VERTICAL:{},px:n=>n,GLib:{getenv:()=>'',DateTime:{new_local:()=>({format:()=> 'NOVEMBER'}),getenv:()=>'',new_from_unix_local:()=>({format:()=> 'Thursday'})}},Pango:{EllipsizeMode:{END:1},Alignment:{CENTER:1}}};
const {calendarLayout,calendarCellWidth,CalendarPage}=vm.runInNewContext(source+'\n({calendarLayout,calendarCellWidth,CalendarPage})',ctx);
for(const height of [pageHeight,largeHeight]){
    const dims=calendarLayout(height);
    assert.equal(dims.month,dims.cell*7);
    assert.equal(dims.grid,height-45);
    assert.equal(dims.stripCities,height===pageHeight?2:3);
    for(const scale of [1,1.25,1.5,1.75,2]){
        const widths=Array.from({length:7},(_,i)=>calendarCellWidth(i,dims.cell,scale));
        assert.equal(widths.reduce((a,b)=>a+b,0),Math.round(dims.month*scale));
        assert.ok(Math.max(...widths)-Math.min(...widths)<=1);
        for(const month of [new Date(2026,1,1),new Date(2026,7,1),new Date(2026,10,1)]){
            for(const weekStart of [0,1,6]){
                const page=new CalendarPage(); Object.assign(page,{_calendarLayout:dims,_calendarScale:scale,_gridHeight:dims.grid,layout_manager:{},_monthColumn:new Actor(),_grid:new Actor(),_weekdayLabels:Array.from({length:7},()=>new Actor()),_monthName:{},_year:{},_month:month,_weekStart:weekStart,_today:new Date(2026,10,26),_selected:new Date(2026,10,27),_weekend:[0,6]});
                page._renderMonth(new Set([1,15]));
                const rows=page._grid.children;
                assert.ok(rows.length>=4 && rows.length<=6);
                assert.ok(rows.reduce((a,row)=>a+row.height,0)<=dims.grid);
                assert.equal(page._dayButtons.length,new Date(month.getFullYear(),month.getMonth()+1,0).getDate());
                assert.equal(page._monthColumn.width,Math.round(dims.month*scale));
                assert.equal(page.layout_manager.spacing,Math.round(dims.gap*scale));
                assert.deepEqual(page._weekdayLabels.map(a=>a.width),widths);
                for(const row of rows)assert.deepEqual(Array.from(row.children,a=>a.width),widths);
            }
        }
    }
}
const headerPage=new CalendarPage();
headerPage._buildMonth();
assert.equal(headerPage._weekdayLabels.length,7);
for(const cell of headerPage._weekdayLabels){
 assert.equal(cell.style_class,'isle-cal-cell');
 assert.equal(cell.children.length,1);
 assert.equal(cell.children[0].x_align,ctx.Clutter.ActorAlign.CENTER);
 assert.equal(cell.children[0].clutter_text.line_alignment,ctx.Pango.Alignment.CENTER);
}
assert.doesNotMatch(source,/import .*weather|_weather|CityWeather|_sky|_showingWeather/i);
console.log('PASS: native Calendar grid, date count, weekday alignment, 4–6 rows, both sizes and fractional UI scale.');
