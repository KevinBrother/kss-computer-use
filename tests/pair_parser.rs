//! Pure parser contract: do not initialize any native backend.
use kss_computer_use::runtime::actions::parse_action;
use serde_json::{json, Value};
fn accepts(items: Vec<Value>) -> bool {
    parse_action(&json!({"kind":"batch","actions":items})).is_ok()
}
#[test]
fn pair_accepts_only_exact_primary_single_click_then_native_single_line() {
    let click = json!({"kind":"click","position":[1,2]});
    let text = json!({"kind":"text_input","text":"字段🙂"});
    assert!(accepts(vec![click.clone(), text.clone()]));
    assert!(accepts(vec![
        json!({"kind":"click","position":[3,4],"button":"left","count":1}),
        json!({"kind":"text_input","text":"x","method":"native"})
    ]));
    for items in [
        vec![click.clone()],
        vec![text.clone(), click.clone()],
        vec![click.clone(), click.clone()],
        vec![click.clone(), text.clone(), text.clone()],
        vec![text.clone(), click.clone(), text.clone()],
    ] {
        assert!(!accepts(items.clone()), "{items:?}");
    }
    for bad in [
        json!({"kind":"move","position":[1,2]}),
        json!({"kind":"click","position":[1,2],"count":2}),
        json!({"kind":"click","position":[1,2],"button":"right"}),
        json!({"kind":"click","position":[1,2],"button":"middle"}),
        json!({"kind":"click","position":[1,2],"extra":1}),
    ] {
        assert!(!accepts(vec![bad, text.clone()]));
    }
    for bad in [
        json!({"kind":"text_input","text":""}),
        json!({"kind":"text_input","text":"x\n"}),
        json!({"kind":"text_input","text":"x\t"}),
        json!({"kind":"text_input","text":"x\u{2028}"}),
        json!({"kind":"text_input","text":"x".repeat(4097)}),
        json!({"kind":"text_input","text":"x","method":"paste"}),
        json!({"kind":"key_hold","key":"enter","duration_ms":0}),
        json!({"kind":"batch","actions":[text.clone()]}),
    ] {
        assert!(!accepts(vec![click.clone(), bad]));
    }
}
