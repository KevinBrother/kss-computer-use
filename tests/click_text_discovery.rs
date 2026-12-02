//! Older hosts advertise batch but cannot pair pointer input with text.
use kss_computer_use::runtime::{session::capabilities, tool_definitions};
use serde_json::json;

#[test]
fn mixed_recipe_is_discoverable_without_guessing_from_batch() {
    assert_eq!(
        capabilities("mock")["batch_recipes"],
        json!(["keyboard", "click_text"])
    );
    let expected = if std::env::var("RPA_COMPUTER_SYNTHETIC_CLICK_TEXT").as_deref() == Ok("1") {
        json!(["keyboard", "click_text"])
    } else {
        json!(["keyboard"])
    };
    assert_eq!(capabilities("macos")["batch_recipes"], expected);
    for platform in ["windows", "linux", "unknown"] {
        assert_eq!(capabilities(platform)["batch_recipes"], json!([]));
    }
    let tools = tool_definitions();
    let step = tools.iter().find(|t| t.name == "computer_step").unwrap();
    assert!(step.description.contains("click_text"));
}
