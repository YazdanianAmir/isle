// SPDX-License-Identifier: GPL-3.0-or-later
//! Literal port of the accepted M10 routing policy, not a new recognizer.
//! The native diagnostic wire and model result are trusted test-worker inputs.
use super::*;
use regex::Regex;
use std::{cell::RefCell, collections::HashMap};

const GENERIC: &str = "Could you clarify what desktop action you want, if any?";
const REQUESTS: &[&str] = &["command", "polite_request", "indirect_request", "preference"];
const OBJECT_VOLUME: &str = r"(?:(?:the|my|our) )?(?:(?:system|computer|output|playback|speaker) )?(?:volume|sound|audio(?: level)?|sound level)";
const OBJECT_BRIGHTNESS: &str = r"(?:(?:the|my|our) )?(?:(?:screen|display|monitor|computer)(?:'s)? )?(?:brightness|backlight)";
const PREFIX: &str = r"(?:(?:can|could|would) you |(?:i'd like to|i want to|let's) )?(?:please )?";
const END: &str = r"(?: (?:now|please|for me|for now)|, please)?";
const STEP: &str = r"(?: (?:a little|a bit|slightly|a touch|one step|a notch))?";
const SMALL: &str = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen";
const TENS: &str = "twenty thirty forty fifty sixty seventy eighty ninety";
const UNITS: &str = "one|two|three|four|five|six|seven|eight|nine";
const OTHER_LABELS: &[&str] = &["unsupported", "non_actionable", "ambiguous", "missing_parameters"];

// All patterns are static or derived solely from the fixed catalog; user text
// never becomes a regex. Cache compiled patterns for the session's thread.
thread_local! { static PATTERNS: RefCell<HashMap<String, Regex>> = RefCell::new(HashMap::new()); }
fn regex(pattern: &str) -> Regex {
    PATTERNS.with(|cache| cache.borrow_mut().entry(pattern.into()).or_insert_with(|| Regex::new(pattern).expect("fixed M10 regex")).clone())
}
fn has(pattern: &str, text: &str) -> bool { regex(pattern).is_match(text) }
fn full(body: &str) -> Regex { regex(&format!(r"\A{PREFIX}{body}{END}\z")) }
fn string<'a>(v: &'a Value, key: &str) -> &'a str { v[key].as_str().unwrap_or("") }
fn request(s: &str) -> bool { REQUESTS.contains(&s) }
fn scalar(s: &str) -> bool { matches!(s, "volume" | "brightness") }
fn op_from(s: &str) -> Option<Op> { serde_json::from_value(json!(s)).ok() }
fn standard_proof(op: Op) -> Proof { Proof { op, query: op.canonical().expect("parameterless proof").into(), level: None, app: None } }
fn clean(text: &str) -> Option<String> {
    if !text.is_ascii() || text.is_empty() || text.len() > 512 || text.bytes().any(|b| b < 32 || b == 127) { return None; }
    let mut t = text.to_ascii_lowercase().split_ascii_whitespace().collect::<Vec<_>>().join(" ");
    if t.ends_with(['.', '?', '!']) { t.pop(); t.truncate(t.trim_end().len()); }
    (!t.is_empty()).then_some(t)
}
fn level_of(amount: &str) -> Option<Percent> {
    if amount == "half" { return Percent::try_from(50.0).ok(); }
    let words = regex(r"(?:\s*%| percent)\z").replace(amount, "").replace('-', " ");
    let words: Vec<_> = words.split_whitespace().collect();
    let value = if words.len() == 1 && has(r"\A[0-9]{1,3}(?:\.[0-9]+)?\z", words[0]) { words[0].parse().ok()? }
    else if words == ["one", "hundred"] { 100.0 }
    else if !words.is_empty() {
        let mut sum = 0;
        for w in words { sum += if let Some(i) = SMALL.split_whitespace().position(|v| v == w) { i } else { 20 + 10 * TENS.split_whitespace().position(|v| v == w)? }; }
        sum as f64
    } else { return None; };
    Percent::try_from(value).ok()
}
fn proof_for(text: &str, family: &str, apps: &[Application]) -> Option<Proof> {
    let t = clean(text)?;
    if scalar(family) {
        let obj = if family == "volume" { format!(r"(?:{OBJECT_VOLUME}|(?:the |my )?(?:speakers?|speaker level|audio level|playback|computer sound))") }
            else { format!(r"(?:{OBJECT_BRIGHTNESS}|(?:the |my )?(?:screen|display|monitor))") };
        let explicit = if family == "brightness" { OBJECT_BRIGHTNESS } else { obj.as_str() };
        let small = SMALL.replace(' ', "|"); let tens = TENS.replace(' ', "|");
        let amount = format!(r"(?:[0-9]{{1,3}}(?:\.[0-9]+)?\s*(?:%|percent)|(?:(?:{small})|(?:{tens})(?:[ -](?:{UNITS}))?|one hundred) percent|half)");
        let pattern = full(&format!(r"(?:set|put|adjust|change|bring|dial|raise|lower|increase|decrease|reduce) {explicit} (?:to|at) (?P<amount>{amount})"));
        if let Some(m) = pattern.captures(&t) {
            let raw = m.name("amount")?.as_str();
            if let Some(level) = level_of(raw) { return Some(Proof { op: op_from(&format!("{family}_set"))?, query: format!("Set the {family} to {raw}."), level: Some(level), app: None }); }
        }
        for (direction, verbs, adj) in [("up", "raise|increase", if family == "volume" { "louder" } else { "brighter" }), ("down", "lower|reduce|decrease", if family == "volume" { "quieter|softer" } else { "dimmer|less bright" })] {
            let patterns = [format!("(?:{verbs}) {explicit}{STEP}"), format!("(?:turn|bump|nudge) {direction} {explicit}{STEP}"), format!("(?:turn|bump|nudge|take) {explicit} {direction}{STEP}"), format!("make {obj} (?:a bit |a little |slightly )?(?:{adj})")];
            if patterns.iter().any(|p| full(p).is_match(&t)) { return Some(standard_proof(op_from(&format!("{family}_{direction}"))?)); }
        }
    }
    if family == "dnd" {
        for (op, state, verb, position, behavior, prefix) in [(DndOn, "on", "enable", "into", "silence|suppress", "put|switch"), (DndOff, "off", "disable", "out of", "allow|restore", "take|switch")] {
            let patterns = [format!("(?:turn|switch) {state} (?:the )?do not disturb"), format!("(?:turn|switch) (?:the )?do not disturb {state}"), format!("{verb} (?:the )?do not disturb"), format!("(?:{prefix}) (?:the |my )?desktop {position} do not disturb"), format!("(?:{behavior}) (?:my |the )?(?:desktop|system) (?:notifications|notification banners)")];
            if patterns.iter().any(|p| full(p).is_match(&t)) { return Some(standard_proof(op)); }
        }
    }
    if family == "dark_mode" {
        for (state, op) in [("dark", DarkOn), ("light", DarkOff)] {
            let patterns = [format!("(?:switch to|use|enable) (?:the )?{state} (?:mode|theme|appearance)"), format!("(?:set|change) (?:the |my )?(?:system |desktop )?(?:theme|appearance) to {state}"), format!("make (?:the |my )?(?:system |desktop )?theme {state}")];
            if patterns.iter().any(|p| full(p).is_match(&t)) { return Some(standard_proof(op)); }
        }
    }
    if family == "application" {
        for (op, verbs, title) in [(OpenApp, "open|start|launch|bring up|fire up|start up", "Open"), (CloseApp, "close|quit|exit|shut down", "Close")] {
            let mut matching = apps.iter().filter(|a| a.display_name.is_ascii() && full(&format!("(?:{verbs}) (?:the )?{}(?: app)?", regex::escape(&a.display_name.to_ascii_lowercase()))).is_match(&t));
            if let Some(a) = matching.next() {
                if matching.next().is_none() {
                    if op == CloseApp && !a.running { return None; }
                    return Some(Proof { op, query: format!("{title} {}.", a.display_name), level: None, app: Some(ApplicationTarget { desktop_id: a.desktop_id.clone(), display_name: a.display_name.clone() }) });
                }
            }
        }
    }
    if family == "screenshot" && full(r"(?:open|bring up|show) (?:the )?(?:screen capture|screenshot) (?:interface|tool|controls)").is_match(&t) { return Some(standard_proof(Screenshot)); }
    if family == "screen_lock" && full(r"lock (?:the |my )?(?:screen|desktop|computer)").is_match(&t) { return Some(standard_proof(Lock)); }
    None
}

// Diagnostic spans use UTF-8 byte offsets, including when a request is non-ASCII.
fn span_text<'a>(text: &str, span: &'a Value) -> Option<&'a str> {
    let lo = usize::try_from(span["start"].as_u64()?).ok()?;
    let hi = usize::try_from(span["end"].as_u64()?).ok()?;
    let val = span["text"].as_str()?;
    (lo < hi && text.get(lo..hi) == Some(val)).then_some(val)
}
fn evidence(text: &str, items: &Value, value: &str) -> bool {
    items.as_array().is_some_and(|items| items.iter().any(|e| e["value"] == value && span_text(text, &e["span"]).is_some()))
}
// Python re's \w means alphanumeric or underscore, unlike Rust regex's wider
// Unicode word class. Use an explicit boundary for the catalog substring check.
fn word(c: char) -> bool { c == '_' || has(r"[\p{L}\p{N}]",c.encode_utf8(&mut [0u8;4])) }
fn bounded_name(text: &str, name: &str) -> bool {
    // Python re.IGNORECASE also matches I/İ/ı, S/ſ and K/K. For the
    // frozen ASCII catalog these replacements implement those equivalents.
    let text = folded_ascii_words(text); let name = folded_ascii_words(name);
    if name.is_empty() { return false; }
    text.match_indices(name.as_str()).any(|(i, m)| !text[..i].chars().next_back().is_some_and(word) && !text[i+m.len()..].chars().next().is_some_and(word))
}
// These patterns contain literal ASCII words only. Match them with the same
// word-boundary definition as Python's re, not Rust regex's Unicode \w.
fn folded_ascii_words(text: &str) -> String {
    text.chars().map(|c| match c { 'İ' | 'ı' => 'i', 'ſ' => 's', 'K' => 'k', _ => c }).collect::<String>().to_lowercase()
}
fn bounded_matches<'a>(pattern: &str, text: &'a str, leading: bool) -> Vec<regex::Match<'a>> {
    regex(pattern).find_iter(text).filter(|m| (!leading || !text[..m.start()].chars().next_back().is_some_and(word)) && !text[m.end()..].chars().next().is_some_and(word)).collect()
}
fn word_has(pattern: &str, text: &str) -> bool { !bounded_matches(pattern,&folded_ascii_words(text),true).is_empty() }
fn excluded(text: &str, family: &str) -> bool {
    match family { "volume" => word_has(r"microphone|mic|input gain|input level", text), "brightness" => word_has(r"keyboard", text), _ => false }
}
fn menu(text: &str, family: &str, choices: &[Op], detail: &str, question: &str) -> Value {
    json!({"input":text,"decision":"clarification","reason":RECOVERY,"model_consulted":false,"family":family,"choices":choices.iter().map(|o|o.name()).collect::<Vec<_>>(),"recovery_detail":detail,"question":question})
}
fn safe_recovery(text: &str, d: &Value, a: &Value) -> bool {
    let slot = &a["parameter"];
    d["compositional"] == true && !text.is_empty() && text.chars().count() <= 512
        && regex(r"[\p{C}\p{Z}]").find_iter(text).all(|m| m.as_str() == " ")
        && request(string(a,"speech_act")) && a["negation"] == "none" && a["conflicts"] == json!([])
        && !word_has(r"and|or|then",text) && !text.contains([';','\n','\r'])
        && !matches!(string(a,"operation"),"relative_increase"|"relative_decrease"|"conflicting")
        && (slot.is_null() || slot.is_object() && matches!(string(slot,"relation"),"object"|"absolute_target"))
}
fn recover(native: &Value, text: &str, apps: &[Application]) -> Option<Value> {
    let d = &native["diagnostics"]; let a = &d["analysis"];
    if !safe_recovery(text,d,a) { return None; }
    let family = string(a,"family"); let op = string(a,"operation"); let slot = &a["parameter"];
    let reason = string(d,"reason"); let kind = string(native,"outcome"); let grammar = &d["grammar_outcome"];
    let opts = options(family);
    if opts.is_empty() || excluded(text,family) || !evidence(text,&a["family_evidence"],family) { return None; }
    if kind == "rejected" && native["reason"] != d["reason"] { return None; }
    let set = || op_from(&format!("{family}_set"));
    if kind == "missing_parameters" && reason == "missing_parameter" && slot.is_object() && slot["specified"] == false {
        if scalar(family) && op == "set_level" && slot["parameter"] == "level" && native["parameter"] == "level" { return Some(menu(text,family,&[set()?],"missing_level","Choose to enter the desired percentage, or cancel.")); }
        if family == "application" && matches!(op,"open"|"close") && slot["parameter"] == "application" && native["parameter"] == "application" { return Some(menu(text,family,&[op_from(&format!("{op}_app"))?],"missing_application","Choose to select the application, or cancel.")); }
    }
    if kind == "rejected" && reason == "unknown_application" && d["stage"] == "validation" && *grammar == json!({"outcome":"rejected","reason":"unknown_application"}) {
        if family == "application" && matches!(op,"open"|"close") && slot["parameter"] == "application" && slot["relation"] == "object" {
            if let Some(value) = span_text(text,&slot["span"]) {
                if apps.iter().filter(|a| (op != "close" || a.running) && bounded_name(value,&a.display_name)).count() == 1 { return Some(menu(text,family,opts,"application_resolution","I could not resolve the application. Explicitly choose an operation and an installed application, or cancel.")); }
            }
        }
        if family == "screenshot" && matches!(op,"open"|"unknown") && slot.is_null() && a["family_evidence"].as_array().is_some_and(|es| es.iter().any(|e| e["value"] == "screenshot" && span_text(text,&e["span"]).is_some_and(|s| word_has(r"interface|tool|controls|overlay",s)))) { return Some(menu(text,family,opts,"capture_ui_resolution","If you want the screen capture interface, explicitly select it, or cancel.")); }
    }
    if !scalar(family) { return None; }
    if kind == "rejected" && reason == "invalid_level" && d["stage"] == "validation" && op == "set_level" && slot["parameter"] == "level" && slot["relation"] == "absolute_target" && span_text(text,&slot["span"]).is_some() && (grammar["outcome"] == "unsupported" || *grammar == json!({"outcome":"rejected","reason":"invalid_level"})) { return Some(menu(text,family,&[set()?],"unparsed_level","I could not read the percentage. Choose to enter a new explicit percentage, or cancel.")); }
    if kind == "unsupported" && d["stage"] == "resolution" && grammar["outcome"] == "unsupported" && slot.is_null() {
        if reason == "unbound_operation" && op == "set_level" && evidence(text,&a["operation_evidence"],"set_level") { return Some(menu(text,family,&[set()?],"unbound_level","Choose to enter the desired percentage, or cancel.")); }
        if reason == "unsupported_operation" && op == "unknown" { return Some(menu(text,family,opts,"unresolved_scalar_operation","I could not resolve the operation. Explicitly choose the desired adjustment, or cancel.")); }
    }
    None
}

#[derive(Debug, PartialEq, Eq)]
enum Route { Native, Veto, Multiple, Missing, Unresolved, SettingName }
fn native_scope(n: &Value, text: &str) -> Result<Route> {
    let d = &n["diagnostics"]; let a = &d["analysis"]; let kind = string(n,"outcome");
    if !matches!(kind,"recognized"|"unsupported"|"rejected"|"ambiguous"|"missing_parameters") { return Err("unknown native outcome".into()); }
    let neg = string(a,"negation"); let scope = string(a,"speech_act");
    if neg == "setting_name" {
        let t = text.to_lowercase().replace('’',"'"); let names = bounded_matches("do not disturb",&t,true);
        if names.len() != 1 || a["family"] != "dnd" { return Ok(Route::Veto); }
        let m=&names[0]; let rest=format!("{}{}",&t[..m.start()],&t[m.end()..]);
        if !bounded_matches("not|never|no|without",&rest,true).is_empty() || !bounded_matches(r"n['’]t",&rest,false).is_empty() { return Ok(Route::Veto); }
    } else if neg != "none" { return Ok(Route::Veto); }
    if matches!(scope,"alternatives"|"compound_request") { return Ok(Route::Multiple); }
    if kind == "rejected" || !(request(scope) || scope == "ambiguous") || a["conflicts"] != json!([]) { return Ok(Route::Veto); }
    if kind == "ambiguous" { return Ok(Route::Multiple); }
    if kind == "missing_parameters" { return Ok(Route::Missing); }
    if kind == "recognized" { return Ok(if request(scope) && matches!(string(&n["decision"],"status"),"automatic_eligible"|"requires_confirmation") { Route::Native } else { Route::Veto }); }
    let g = &d["grammar_outcome"]; let slot = &a["parameter"];
    let name_only = neg == "setting_name" && g["outcome"] == "rejected" && g["reason"] == "negated";
    if d["reason"] != "unbound_operation" || (g["outcome"] != "unsupported" && !name_only) || matches!(string(a,"operation"),"conflicting"|"relative_increase"|"relative_decrease") || slot.is_object() && matches!(string(slot,"relation"),"relative_amount"|"unspecified_amount") { return Ok(Route::Veto); }
    Ok(if name_only { Route::SettingName } else { Route::Unresolved })
}
fn question(family: &str) -> &'static str { match family {
    "volume" => "Do you want to increase, decrease, or set the output volume, or do something else?",
    "brightness" => "Do you want to increase, decrease, or set screen brightness, or do something else?",
    "dnd" => "Do you want to allow desktop notifications or silence them, or do something else?",
    "dark_mode" => "Do you want the light appearance or dark appearance, or something else?",
    "application" => "Which application and what do you want to do with it?", _ => GENERIC,
}}
fn clarification(mut row: Value, reason: &str, question: &str) -> Value { row["decision"]=json!("clarification"); row["reason"]=json!(reason); row["question"]=json!(question); row }
fn proposal(mut row: Value, intent: &Intent, reason: &str) -> Value {
    row["decision"]=json!("requires_confirmation"); row["reason"]=json!(reason); row["intention"]=json!(intent); row["verified_label"]=json!(label(intent).name()); row["question"]=json!(confirmation(intent)); row
}
fn finish(mut row: Value, recovered: Option<Value>, text: &str) -> Value {
    let reason = string(&row,"reason");
    if let Some(mut recovered) = recovered {
        if matches!(reason,"operation_or_parameters_unverified"|"unresolved_scope_or_family"|"no_grounded_candidate") {
            for k in ["model_consulted","raw_label","frozen_abstained"] { if let Some(v)=row.get(k) { recovered[k]=v.clone(); } }
            return recovered;
        }
    }
    if row["decision"] == "clarification" && matches!(reason,"operation_or_parameters_unverified"|"unresolved_scope_or_family") && row["model_consulted"] == true && row.get("intention").is_none() {
        if let Some(op)=op_from(string(&row,"raw_label")) { if excluded(text,op.family()) { row["decision"]=json!("declined");row["reason"]=json!("v4_unsupported_target");row.as_object_mut().unwrap().remove("question"); } }
    }
    row
}
// None means the classifier must be consulted. The protocol stores the exact
// native report and allows only one resume; it cannot change the request text.
pub(super) fn decide(session: &mut Session, native: &Value, model: Option<&Value>) -> Result<Option<Value>> {
    let text = native["input"].as_str().ok_or("invalid native input")?;
    if native["engine"] != "compositional" { return Err("invalid native engine".into()); }
    let recovered = recover(native,text,&session.apps);
    if recovered.as_ref().is_some_and(|r| r["recovery_detail"] != "unbound_level") { return Ok(recovered); }
    let mut base = json!({"input":text,"decision":"declined","reason":"scope_or_native_veto","model_consulted":false});
    let a = &native["diagnostics"]["analysis"];
    let route = native_scope(native,text)?;
    let end = |row: Value| -> Result<Option<Value>> { Ok(Some(finish(row,recovered.clone(),text))) };
    match route {
        Route::Native => {
            let intent: Intent = serde_json::from_value(native["intention"].clone())?;
            if label(&intent).family() != string(a,"family") { return end(base); }
            if let Intent::OpenApp{application} | Intent::CloseApp{application} = &intent {
                if application.display_name.trim().is_empty() || !has(r"\A[a-zA-Z0-9_.-]+\.desktop\z",&application.desktop_id) { return Err("invalid native application identity".into()); }
            }
            return Ok(Some(proposal(base,&intent,"native_fast_path")));
        },
        Route::Veto => return end(base),
        Route::Multiple => return end(clarification(base,"multiple_or_ambiguous_request","Please specify one unambiguous desktop action, or cancel.")),
        Route::Missing => return end(clarification(base,"missing_parameter",native["decision"]["question"].as_str().filter(|s|!s.is_empty()).unwrap_or(GENERIC))),
        _ => {},
    }
    let Some(model) = model else { return Ok(None); };
    if model["input"] != text { return Err("model/native input mismatch".into()); }
    let candidate = &model["predicted_label"];
    base["model_consulted"]=json!(true);base["raw_label"]=candidate.clone();base["frozen_abstained"]=model["abstained"].clone();base["reason"]=json!("no_grounded_candidate");
    let Some(op)=op_from(candidate.as_str().unwrap_or("")) else {
        if !candidate.is_null() && !candidate.as_str().is_some_and(|s| OTHER_LABELS.contains(&s)) { return Err("unknown model label".into()); }
        return end(base);
    };
    let score = model["score"].as_f64(); let abstained = model["abstained"].as_bool(); let reason = &model["abstention_reason"]; let top = model["top_candidates"].as_array().and_then(|v|v.first());
    if !model["tokens"].as_u64().is_some_and(|v|(1..=64).contains(&v)) || abstained != Some(!reason.is_null()) || !(reason.is_null() || reason == "below_validation_threshold") || !score.is_some_and(|v|v.is_finite() && (0.0..=1.0).contains(&v)) || !top.is_some_and(|t| t.is_object() && t["label"] == *candidate && t["score"].as_f64() == score) { return Err("malformed model candidate".into()); }
    let family = op.family(); let native_family = string(a,"family");
    if route == Route::SettingName && family != "dnd" { return end(base); }
    if native_family != "unknown" && native_family != family { return end(clarification(base,"family_disagreement",GENERIC)); }
    if let Some(proof) = proof_for(text,family,&session.apps) {
        session.validations = session.validations.checked_add(1).ok_or("validation count exhausted")?;
        let outcome = GrammarRecognizer.resolve(&proof.query,&session.catalog);
        if matches!(decision::decide(&outcome,None,true),Decision::AutomaticEligible|Decision::RequiresConfirmation{..}) {
            if let RecognitionOutcome::Recognized{intention}=outcome {
                if proof.matches(&intention) { let mut row=proposal(base,&intention,"canonical_native_validation");row["canonical_query"]=json!(proof.query);return end(row); }
            }
        }
        base["reason"]=json!("canonical_native_declined"); return end(base);
    }
    if native_family == family && request(string(a,"speech_act")) { return end(clarification(base,"operation_or_parameters_unverified",question(family))); }
    end(clarification(base,"unresolved_scope_or_family",GENERIC))
}

#[cfg(test)]
mod tests {
    use super::*;
    const CAT:&[u8]=br#"[{"display_name":"Firefox","desktop_id":"firefox.desktop","running":true}]"#;
    fn native(text:&str,family:&str,scope:&str,negation:&str)->Value { json!({"input":text,"engine":"compositional","outcome":"unsupported","diagnostics":{"reason":"unbound_operation","grammar_outcome":{"outcome":"unsupported"},"analysis":{"family":family,"speech_act":scope,"negation":negation,"conflicts":[],"operation":"unknown"}}}) }
    fn model(text:&str,label:&str)->Value { json!({"input":text,"predicted_label":label,"abstained":true,"abstention_reason":"below_validation_threshold","score":0.5,"tokens":7,"top_candidates":[{"label":label,"score":0.5}]}) }
    #[test] fn bounded_proofs() {
        let s=Session::new(CAT).unwrap();
        for (text,family,op) in [("Could you set the output volume to twenty-five percent, please?","volume",VolumeSet),("Make my screen slightly brighter.","brightness",BrightnessUp),("Switch my desktop out of Do Not Disturb.","dnd",DndOff),("Use light appearance.","dark_mode",DarkOff),("Start Firefox app.","application",OpenApp),("Show the screenshot tool.","screenshot",Screenshot),("Lock my computer.","screen_lock",Lock)] { assert_eq!(proof_for(text,family,&s.apps).unwrap().op,op,"{text}"); }
        for (text,family) in [("Set screen to 50%.","brightness"),("Set volume to 101%.","volume"),("Set volume to twenty twenty percent.","volume"),("Set microphone volume to 50%.","volume"),("Don't lock my screen.","screen_lock"),("Open Firefox and lock.","application"),("Open screenshots folder.","screenshot")] { assert!(proof_for(text,family,&s.apps).is_none(),"{text}"); }
    }
    #[test] fn veto_and_lazy() { let mut s=Session::new(CAT).unwrap();let t="Increase volume."; for scope in ["informational_question","hypothetical","quoted_or_reported"] { assert_eq!(decide(&mut s,&native(t,"volume",scope,"none"),None).unwrap().unwrap()["decision"],"declined"); } assert!(decide(&mut s,&native(t,"volume","command","none"),None).unwrap().is_none()); assert_eq!(s.validations,0); }
    #[test] fn actual_canonical_validation() { let mut s=Session::new(CAT).unwrap();let t="Set the system volume to 27%."; let n=native(t,"volume","command","none");let p=decide(&mut s,&n,Some(&model(t,"volume_down"))).unwrap().unwrap();assert_eq!(p["decision"],"requires_confirmation");assert_eq!(p["verified_label"],"volume_set");assert_eq!(p["intention"]["adjustment"]["level"],27.0);assert_eq!(s.validations,1); }
    #[test] fn malformed_model_and_wrong_family() { let mut s=Session::new(CAT).unwrap();let t="Increase volume.";let n=native(t,"volume","command","none");assert!(decide(&mut s,&n,Some(&model("wrong","volume_up"))).is_err());let p=decide(&mut s,&n,Some(&model(t,"brightness_up"))).unwrap().unwrap();assert_eq!(p["reason"],"family_disagreement");assert_eq!(s.validations,0); }
    #[test] fn exact_spans_and_recovery() { let t="é Firefox browser";let span=json!({"start":3,"end":10,"text":"Firefox"});assert_eq!(span_text(t,&span),Some("Firefox"));assert!(span_text(t,&json!({"start":1,"end":10,"text":"Firefox"})).is_none());assert!(bounded_name("Firefox browser","Firefox"));assert!(!bounded_name("NotFirefox","Firefox")); }
}
