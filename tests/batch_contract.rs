//! Discovery and preflight tests. Never open a desktop or instantiate an OS backend.
use kss_computer_use::runtime::{actions::parse_action, session::capabilities, tool_definitions};
use serde_json::json;

#[test]
fn advertised_batch_separates_bounded_keyboard_and_exact_click_text_recipes() {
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
    let recipes = items["oneOf"].as_array().expect("separate recipes");
    assert_eq!(recipes.len(), 2);
    let pair = &recipes[1];
    assert_eq!(pair["minItems"], 2);
    assert_eq!(pair["maxItems"], 2);
    let pair_items = pair["items"]["oneOf"].as_array().unwrap();
    assert_eq!(pair_items.len(), 2);
    assert_eq!(pair_items[0]["properties"]["button"]["const"], "left");
    assert_eq!(pair_items[0]["properties"]["count"]["const"], 1);
    assert_eq!(pair_items[1]["properties"]["method"]["const"], "native");
    assert_eq!(
        pair["allOf"][0]["prefixItems"][0]["properties"]["kind"]["const"],
        "click"
    );
    assert_eq!(
        pair["allOf"][0]["prefixItems"][1]["properties"]["kind"]["const"],
        "text_input"
    );
    let variants = recipes[0]["items"]["oneOf"].as_array().unwrap();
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
