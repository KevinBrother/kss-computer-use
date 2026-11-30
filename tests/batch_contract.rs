//! Discovery and preflight tests. Never open a desktop or instantiate an OS backend.
use kss_computer_use::runtime::{actions::parse_action, session::capabilities, tool_definitions};
use serde_json::json;

#[test]
fn advertised_batch_is_bounded_keyboard_only_and_matches_capabilities() {
    let tools = tool_definitions();
    let step = tools.iter().find(|t| t.name == "computer_step").unwrap();
    let action = step.input_schema["properties"]["action"]["oneOf"]
        .as_array()
        .unwrap()
        .iter()
        .find(|v| v["properties"]["kind"]["const"] == "batch")
        .unwrap();
    let caps = capabilities("mock");
    for platform in ["windows", "linux", "unrecognized"] {
        assert!(!capabilities(platform)["actions"]
            .as_array()
            .unwrap()
            .contains(&json!("batch")));
    }
    assert!(caps["actions"]
        .as_array()
        .unwrap()
        .contains(&json!("batch")));
    let items = &action["properties"]["actions"];
    assert_eq!(items["minItems"], 1);
    assert_eq!(items["maxItems"], 8);
    assert_eq!(items["maxItems"], caps["limits"]["batch_actions_max"]);
    let variants = items["items"]["oneOf"].as_array().unwrap();
    let kinds: Vec<_> = variants
        .iter()
        .map(|i| i["properties"]["kind"]["const"].as_str().unwrap())
        .collect();
    assert_eq!(kinds, ["text_input", "key_chord", "key_hold"]);
    assert_eq!(variants[0]["properties"]["method"]["const"], "native");
    assert_eq!(
        variants[0]["properties"]["text"]["maxLength"],
        caps["limits"]["batch_text_chars_max"]
    );
    assert_eq!(
        variants[2]["properties"]["key"]["enum"],
        json!(["enter", "return", "tab"])
    );
    assert_eq!(variants[2]["properties"]["duration_ms"]["const"], 0);
}

#[test]
fn combined_text_ceiling_counts_scalars_not_bytes() {
    for n in [2048, 2049] {
        let value = json!({"kind":"batch","actions":[
            {"kind":"text_input","text":"界".repeat(2048)},
            {"kind":"text_input","text":"🙂".repeat(n)}]});
        assert_eq!(parse_action(&value).is_ok(), n == 2048);
    }
}
