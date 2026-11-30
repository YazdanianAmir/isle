// SPDX-License-Identifier: GPL-3.0-or-later
//! M13.1 choice-state and M13.2 routing seams. No executor or embedded model.
use isle_local_nlu::{
    catalog::{Application, Catalog},
    decision::{self, Decision},
    grammar::GrammarRecognizer,
    intent::{Adjustment, ApplicationTarget, Intent, Percent, SwitchState},
    recognition::{IntentRecognizer, RecognitionOutcome},
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{error::Error, fs, io::{self, BufRead, Write}};

#[path = "routing.rs"]
mod routing;

type Result<T> = std::result::Result<T, Box<dyn Error>>;
const MENU_QUESTION: &str = "If you want one of these desktop actions, explicitly choose it. Otherwise cancel.";
const RECOVERY: &str = "v4_explicit_recovery";

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Op { OpenApp, CloseApp, VolumeUp, VolumeDown, VolumeSet, BrightnessUp, BrightnessDown, BrightnessSet, DarkOff, DarkOn, DndOff, DndOn, Screenshot, Lock }
use Op::*;
impl Op {
    fn name(self) -> &'static str { match self {
        OpenApp=>"open_app", CloseApp=>"close_app", VolumeUp=>"volume_up", VolumeDown=>"volume_down", VolumeSet=>"volume_set",
        BrightnessUp=>"brightness_up", BrightnessDown=>"brightness_down", BrightnessSet=>"brightness_set", DarkOff=>"dark_off", DarkOn=>"dark_on",
        DndOff=>"dnd_off", DndOn=>"dnd_on", Screenshot=>"screenshot", Lock=>"lock",
    }}
    fn family(self) -> &'static str { match self {
        OpenApp|CloseApp=>"application", VolumeUp|VolumeDown|VolumeSet=>"volume", BrightnessUp|BrightnessDown|BrightnessSet=>"brightness",
        DarkOff|DarkOn=>"dark_mode", DndOff|DndOn=>"dnd", Screenshot=>"screenshot", Lock=>"screen_lock",
    }}
    fn canonical(self) -> Option<&'static str> { Some(match self {
        VolumeUp=>"Increase the volume.", VolumeDown=>"Decrease the volume.", BrightnessUp=>"Increase the brightness.", BrightnessDown=>"Decrease the brightness.",
        DarkOn=>"Turn on dark mode.", DarkOff=>"Turn off dark mode.", DndOn=>"Turn on Do Not Disturb.", DndOff=>"Turn off Do Not Disturb.",
        Screenshot=>"Open the screenshot interface.", Lock=>"Lock the screen.", _=>return None,
    })}
}
fn options(family: &str) -> &'static [Op] { match family {
    "application"=>&[OpenApp,CloseApp], "volume"=>&[VolumeUp,VolumeDown,VolumeSet], "brightness"=>&[BrightnessUp,BrightnessDown,BrightnessSet],
    "dark_mode"=>&[DarkOff,DarkOn], "dnd"=>&[DndOff,DndOn], "screenshot"=>&[Screenshot], "screen_lock"=>&[Lock], _=>&[],
}}
fn label(intent: &Intent) -> Op { match intent {
    Intent::OpenApp{..}=>OpenApp, Intent::CloseApp{..}=>CloseApp,
    Intent::Volume{adjustment}=>match adjustment {Adjustment::Increase=>VolumeUp,Adjustment::Decrease=>VolumeDown,Adjustment::Set{..}=>VolumeSet},
    Intent::Brightness{adjustment}=>match adjustment {Adjustment::Increase=>BrightnessUp,Adjustment::Decrease=>BrightnessDown,Adjustment::Set{..}=>BrightnessSet},
    Intent::DarkMode{state}=>if *state==SwitchState::Enable {DarkOn}else{DarkOff},
    Intent::Dnd{state}=>if *state==SwitchState::Enable {DndOn}else{DndOff},
    Intent::OpenScreenshotInterface=>Screenshot, Intent::LockScreen=>Lock,
}}
// Python's confirmation uses str(float). Rust's shortest decimal Debug
// representation agrees for ordinary percentages; pad scientific exponents.
fn display_level(level: f64) -> String {
    let raw=format!("{level:?}");
    if let Some((mantissa,exponent))=raw.split_once('e') {
        if let Ok(exp)=exponent.parse::<i32>() { return format!("{mantissa}e{exp:+03}"); }
    }
    raw
}
fn confirmation(intent: &Intent) -> String { match intent {
    Intent::OpenApp{application}|Intent::CloseApp{application}=>format!("{} {} ({})?", if label(intent)==OpenApp {"Open"}else{"Close"}, application.display_name, application.desktop_id),
    Intent::Volume{adjustment}|Intent::Brightness{adjustment}=>{
        let target=if label(intent).family()=="volume" {"output volume"}else{"screen brightness"};
        match adjustment {Adjustment::Set{level}=>format!("Set {target} to {}%?", display_level(level.get())), Adjustment::Increase=>format!("Increase {target} by one default step?"), Adjustment::Decrease=>format!("Decrease {target} by one default step?")}
    },
    _=>match label(intent) {DarkOn=>"Switch to dark appearance?", DarkOff=>"Switch to light appearance?", DndOn=>"Silence desktop notifications by enabling Do Not Disturb?", DndOff=>"Allow desktop notifications by disabling Do Not Disturb?", Screenshot=>"Open the screen capture interface?", Lock=>"Lock the screen?", _=>unreachable!()}.into(),
}}

#[derive(Debug)]
struct Proof { op: Op, query: String, level: Option<Percent>, app: Option<ApplicationTarget> }
impl Proof {
    fn matches(&self, intent: &Intent) -> bool {
        if label(intent)!=self.op {return false;}
        if let Some(expected)=self.level {
            return match intent {Intent::Volume{adjustment:Adjustment::Set{level}}|Intent::Brightness{adjustment:Adjustment::Set{level}}=>*level==expected, _=>false};
        }
        if let Some(expected)=&self.app {
            return match intent {Intent::OpenApp{application}|Intent::CloseApp{application}=>application==expected, _=>false};
        }
        true // typed relative adjustments cannot carry an absolute level
    }
}
fn digits(s: &str) -> bool { (1..=3).contains(&s.len()) && s.bytes().all(|b|b.is_ascii_digit()) }
fn explicit_level(s: &str) -> Option<Percent> {
    let (whole, fractional)=s.split_once('.').map_or((s,None), |(a,b)|(a,Some(b)));
    if !digits(whole) || fractional.is_some_and(|s|!digits(s)) {return None;}
    Percent::try_from(s.parse::<f64>().ok()?).ok()
}
fn explicit_proof(op: Op, apps: &[Application], level: &Value, id: &Value) -> Option<Proof> {
    let mut proof=Proof{op,query:String::new(),level:None,app:None};
    match op {
        VolumeSet|BrightnessSet=>{
            if !id.is_null(){return None;}
            let raw=level.as_str()?;
            proof.level=Some(explicit_level(raw)?);
            proof.query=format!("Set the {} to {raw}%.", op.family());
        },
        OpenApp|CloseApp=>{
            if !level.is_null(){return None;}
            let id=id.as_str()?;
            let mut matching=apps.iter().filter(|a|a.desktop_id==id && (op==OpenApp||a.running));
            let app=matching.next()?;
            if matching.next().is_some(){return None;}
            proof.query=format!("{} {}.",if op==OpenApp{"Open"}else{"Close"},app.display_name);
            proof.app=Some(ApplicationTarget{display_name:app.display_name.clone(),desktop_id:app.desktop_id.clone()});
        },
        _=>{
            if !level.is_null() || !id.is_null(){return None;}
            proof.query=op.canonical()?.into();
        },
    }
    Some(proof)
}
#[derive(Debug)]
struct PendingChoice { turn: u64, operations: Vec<Op> }
struct Session { turn:u64, pending:Option<PendingChoice>, apps:Vec<Application>, catalog:Catalog, validations:u64 }
impl Session {
    fn new(bytes: &[u8]) -> Result<Self> {
        Ok(Self{turn:0,pending:None,apps:serde_json::from_slice(bytes)?,catalog:Catalog::from_reader(bytes)?,validations:0})
    }
    fn begin(&mut self, mut row:Value) -> Result<Value> {
        self.pending=None;
        self.turn=self.turn.checked_add(1).ok_or("turn exhausted")?;
        let obj=row.as_object_mut().ok_or("expected routed object")?;
        let reason=obj.get("reason").and_then(Value::as_str);
        let (family, ops, question, reason) = if reason==Some(RECOVERY) {
            let family=obj.get("family").and_then(Value::as_str).ok_or("missing recovery family")?;
            let allowed=options(family);
            let ops:Vec<Op>=serde_json::from_value(obj.get("choices").cloned().ok_or("missing choices")?)?;
            let ordered:Vec<_>=allowed.iter().copied().filter(|op|ops.contains(op)).collect();
            if obj.get("decision").and_then(Value::as_str)!=Some("clarification") || !obj.get("model_consulted").is_some_and(Value::is_boolean) || obj.contains_key("intention") || ops.is_empty() || ordered!=ops {return Err("malformed recovery menu".into());}
            (family.to_owned(),ops,obj.get("question").and_then(Value::as_str).ok_or("missing question")?.to_owned(),RECOVERY)
        } else {
            if obj.get("decision").and_then(Value::as_str)!=Some("clarification") || !matches!(reason,Some("operation_or_parameters_unverified"|"unresolved_scope_or_family")) || obj.get("model_consulted").and_then(Value::as_bool)!=Some(true) || obj.contains_key("intention") {return Ok(row);}
            let Ok(op)=serde_json::from_value::<Op>(obj.get("raw_label").cloned().unwrap_or(Value::Null)) else {return Ok(row);};
            (op.family().to_owned(),options(op.family()).to_vec(),MENU_QUESTION.to_owned(),"model_assisted_choice")
        };
        obj.insert("decision".into(),json!("explicit_choice_required")); obj.insert("reason".into(),json!(reason));
        obj.insert("family".into(),json!(family)); obj.insert("choices".into(),json!(ops.iter().map(|op|op.name()).collect::<Vec<_>>()));
        obj.insert("question".into(),json!(question)); obj.insert("turn".into(),json!(self.turn));
        self.pending=Some(PendingChoice{turn:self.turn,operations:ops});
        Ok(row)
    }
    fn select(&mut self, turn:Value, operation:Value, level:Value, desktop_id:Value) -> Result<Value> {
        // Consume before any checks or grammar invocation, including stale, invalid and cancel.
        let pending=self.pending.take();
        let mut base=json!({"decision":"declined","reason":"invalid_or_stale_choice","turn":turn});
        let Some(pending)=pending else{return Ok(base);};
        if turn.as_u64()!=Some(pending.turn){return Ok(base);}
        if operation.as_str()==Some("cancel"){base["reason"]=json!("user_cancelled");return Ok(base);}
        let Ok(op)=serde_json::from_value::<Op>(operation) else{return Ok(base);};
        if !pending.operations.contains(&op){return Ok(base);}
        let Some(proof)=explicit_proof(op,&self.apps,&level,&desktop_id) else {base["reason"]=json!("invalid_explicit_parameter");return Ok(base);};
        self.validations=self.validations.checked_add(1).ok_or("validation count exhausted")?;
        let outcome=GrammarRecognizer.resolve(&proof.query,&self.catalog);
        if matches!(decision::decide(&outcome,None,true),Decision::AutomaticEligible|Decision::RequiresConfirmation{..}) {
            if let RecognitionOutcome::Recognized{intention}=outcome {
                if proof.matches(&intention) {
                    return Ok(json!({"decision":"requires_confirmation","reason":"explicit_user_choice_validated","turn":turn,"intention":intention,"verified_label":op.name(),"question":confirmation(&intention),"canonical_query":proof.query,"origin":"user_selected_new_action"}));
                }
            }
        }
        base["reason"]=json!("canonical_native_declined"); Ok(base)
    }
}
/// In-process policy boundary: accepts only request text and explicit selections.
/// The trusted model callback is supplied by the Rust runtime, never the wire client.
pub struct RuntimePolicy { session: Session, model_calls: u64 }

impl RuntimePolicy {
    pub fn new(catalog_bytes: &[u8]) -> Result<Self> {
        Ok(Self { session: Session::new(catalog_bytes)?, model_calls: 0 })
    }

    fn envelope(&self, row: Value) -> Value {
        json!({"row":row,"pending":self.session.pending.is_some(),"turn":self.session.turn,
            "validation_calls":self.session.validations})
    }

    pub fn begin<F>(&mut self, text: &str, predict: F) -> Result<Value>
    where F: FnOnce(&str) -> Result<Value> {
        self.session.pending = None;
        let started = std::time::Instant::now();
        let (outcome, diagnostics) = isle_local_nlu::compositional::CompositionalRecognizer
            .explain_resolved(text, &self.session.catalog);
        let recognition_ns = started.elapsed().as_nanos();
        let decision = decision::decide(&outcome, diagnostics.as_ref(), false);
        // Match the frozen recognizer CLI report, including flattened typed outcome.
        #[derive(serde::Serialize)]
        struct NativeReport<'a> {
            engine: &'static str,
            input: &'a str,
            recognition_ns: u128,
            #[serde(skip_serializing_if = "Option::is_none")]
            diagnostics: Option<Value>,
            #[serde(flatten)]
            outcome: RecognitionOutcome,
            decision: Decision,
        }
        let native = serde_json::to_value(NativeReport { engine: "compositional", input: text,
            recognition_ns, diagnostics, outcome, decision })?;
        let mut model = Value::Null;
        let routed = match routing::decide(&mut self.session, &native, None)? {
            Some(row) => row,
            None => {
                self.model_calls = self.model_calls.checked_add(1).ok_or("model count exhausted")?;
                model = predict(text)?;
                routing::decide(&mut self.session, &native, Some(&model))?
                    .ok_or("model response not consumed")?
            }
        };
        let row = self.session.begin(routed)?;
        let mut response = self.envelope(row);
        response["native"] = native;
        response["model"] = model;
        Ok(response)
    }

    pub fn select(&mut self, turn: Value, operation: Value, level: Value, desktop_id: Value) -> Result<Value> {
        let row = self.session.select(turn, operation, level, desktop_id)?;
        Ok(self.envelope(row))
    }

    pub fn counters(&self) -> Value {
        json!({"model_calls":self.model_calls,"validation_calls":self.session.validations,
            "turn":self.session.turn,"pending":self.session.pending.is_some()})
    }
}

#[derive(Deserialize)]
#[serde(tag="command",rename_all="snake_case",deny_unknown_fields)]
enum Request {
    Begin{row:Value},
    Route{native:Value},
    Resume{turn:u64, model:Value},
    Select{turn:Value,operation:Value,#[serde(default)]level:Value,#[serde(default)]desktop_id:Value},
}
fn run() -> Result<()> {
    let args:Vec<_>=std::env::args_os().collect();
    let routing_mode = args.len()==3 && args[2].as_os_str()==std::ffi::OsStr::new("--routing");
    if args.len()!=2 && !routing_mode{return Err("usage: isle-nlu-policy CATALOG [--routing]".into());}
    let mut session=Session::new(&fs::read(&args[1])?)?;
    let mut awaiting:Option<(u64,Value)>=None;
    let mut stdout=io::stdout().lock();
    for line in io::stdin().lock().lines(){
        let request=serde_json::from_str::<Request>(&line?)?;
        let row=match request {
            Request::Begin{row} if !routing_mode=>session.begin(row)?,
            Request::Route{native} if routing_mode && awaiting.is_none()=>{
                session.pending=None;
                match routing::decide(&mut session,&native,None)? {
                    Some(row)=>session.begin(row)?,
                    None=>{
                        let turn=session.turn.checked_add(1).ok_or("turn exhausted")?;
                        serde_json::to_writer(&mut stdout,&json!({"need_model":true,"turn":turn,"input":native["input"],"pending":false,"validation_calls":session.validations}))?;
                        writeln!(stdout)?; stdout.flush()?;
                        awaiting=Some((turn,native));
                        continue;
                    }
                }
            },
            Request::Resume{turn,model} if routing_mode=>{
                let (expected,native)=awaiting.take().ok_or("no pending model request")?;
                if turn!=expected {return Err("stale model response".into());}
                let row=routing::decide(&mut session,&native,Some(&model))?.ok_or("model response not consumed")?;
                session.begin(row)?
            },
            Request::Select{turn,operation,level,desktop_id} if awaiting.is_none()=>session.select(turn,operation,level,desktop_id)?,
            _=>return Err("unexpected policy command or unfinished model request".into()),
        };
        serde_json::to_writer(&mut stdout,&json!({"row":row,"pending":session.pending.is_some(),"turn":session.turn,"validation_calls":session.validations}))?;
        writeln!(stdout)?; stdout.flush()?;
    }
    Ok(())
}
fn main(){if let Err(e)=run(){eprintln!("Native policy error: {e}");std::process::exit(2);}}

#[cfg(test)]
mod tests {
    use super::*;
    const CAT:&[u8]=br#"[{"display_name":"Firefox","desktop_id":"firefox.desktop","running":true},{"display_name":"Editor","desktop_id":"editor.desktop"}]"#;
    fn menu(op:&str)->Value{json!({"input":"fixture","decision":"clarification","reason":"unresolved_scope_or_family","model_consulted":true,"raw_label":op})}
    fn select(s:&mut Session,turn:Value,op:&str,level:Value,id:Value)->Value{s.select(turn,json!(op),level,id).unwrap()}
    #[test] fn registry_and_order(){let mut s=Session::new(CAT).unwrap();for op in [OpenApp,CloseApp,VolumeUp,VolumeDown,VolumeSet,BrightnessUp,BrightnessDown,BrightnessSet,DarkOff,DarkOn,DndOff,DndOn,Screenshot,Lock]{let r=s.begin(menu(op.name())).unwrap();assert_eq!(r["choices"],json!(options(op.family()).iter().map(|x|x.name()).collect::<Vec<_>>()));}}
    #[test] fn explicit_levels(){for x in ["0","100","42.125","000","0.001"]{assert!(explicit_level(x).is_some());}for x in ["101","1e1","-1"," 1","1.","1.0000","١","35% then lock"]{assert!(explicit_level(x).is_none());}let mut s=Session::new(CAT).unwrap();let r=s.begin(menu("volume_set")).unwrap();let p=select(&mut s,r["turn"].clone(),"volume_set",json!("42.5"),Value::Null);assert_eq!(p["decision"],"requires_confirmation");assert_eq!(p["intention"]["adjustment"]["level"],42.5);assert_eq!(p["question"],"Set output volume to 42.5%?");}
    #[test] fn stale_consumes_current(){let mut s=Session::new(CAT).unwrap();let a=s.begin(menu("dnd_on")).unwrap();let b=s.begin(menu("volume_set")).unwrap();for (turn,op) in [(a["turn"].clone(),"dnd_off"),(b["turn"].clone(),"volume_set")]{assert_eq!(select(&mut s,turn,op,Value::Null,Value::Null)["reason"],"invalid_or_stale_choice");}assert_eq!(s.validations,0);}
    #[test] fn cancel_and_invalid_parameter(){let mut s=Session::new(CAT).unwrap();for (op,level,reason) in [("cancel",Value::Null,"user_cancelled"),("volume_set",json!(35),"invalid_explicit_parameter"),("yes",Value::Null,"invalid_or_stale_choice")]{let r=s.begin(menu("volume_set")).unwrap();let p=select(&mut s,r["turn"].clone(),op,level,Value::Null);assert_eq!(p["reason"],reason);assert!(p.get("intention").is_none());assert!(s.pending.is_none());}assert_eq!(s.validations,0);}
    #[test] fn application_identity_and_running(){let mut s=Session::new(CAT).unwrap();for (id,decision) in [("editor.desktop","declined"),("firefox.desktop","requires_confirmation")]{let r=s.begin(menu("close_app")).unwrap();let p=select(&mut s,r["turn"].clone(),"close_app",Value::Null,json!(id));assert_eq!(p["decision"],decision);}assert_eq!(s.validations,1);}
    #[test] fn recovery_order_and_veto(){let mut s=Session::new(CAT).unwrap();let mut r=json!({"decision":"clarification","reason":RECOVERY,"model_consulted":false,"family":"volume","choices":["volume_set"],"question":"new level"});assert_eq!(s.begin(r.clone()).unwrap()["choices"],json!(["volume_set"]));r["choices"]=json!(["volume_set","volume_up"]);assert!(s.begin(r).is_err());assert!(s.pending.is_none());let veto=json!({"decision":"declined","reason":"scope_or_native_veto","model_consulted":false});assert_eq!(s.begin(veto.clone()).unwrap(),veto);}
    #[test]
    fn all_operations_use_real_grammar() {
        let mut session = Session::new(CAT).unwrap();
        for op in [OpenApp, CloseApp, VolumeUp, VolumeDown, VolumeSet,
                   BrightnessUp, BrightnessDown, BrightnessSet, DarkOff, DarkOn,
                   DndOff, DndOn, Screenshot, Lock] {
            let row = session.begin(menu(op.name())).unwrap();
            let level = if matches!(op, VolumeSet | BrightnessSet) { json!("37") } else { Value::Null };
            let id = if matches!(op, OpenApp | CloseApp) { json!("firefox.desktop") } else { Value::Null };
            let selected = select(&mut session, row["turn"].clone(), op.name(), level, id);
            assert_eq!(selected["decision"], "requires_confirmation", "{op:?}: {selected}");
            assert_eq!(selected["verified_label"], op.name());
            assert!(session.pending.is_none());
        }
        assert_eq!(session.validations, 14);
    }
    #[test] fn proof_rejects_mismatched_typed_intention(){let p=explicit_proof(VolumeSet,&[],&json!("27"),&Value::Null).unwrap();let i:Intent=serde_json::from_value(json!({"intent":"volume","adjustment":{"kind":"set","level":28}})).unwrap();assert!(!p.matches(&i));}
}
