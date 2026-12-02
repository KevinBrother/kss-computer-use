//! Bounded keyboard recipes and exactly one synthetic click/text pair.
use super::actions::{parse_action, Action, MouseButton, TEXT_MAX_CHARS};
use super::error::{codes, ToolError};
use crate::backend::keys::parse_key;
use serde::Serialize;
use serde_json::{json, Value};
use std::collections::HashSet;
use std::ops::Range;

pub const MAX_ITEMS: usize = 8;

/// The private item list is constructed only after whole-recipe validation.
#[derive(Debug, Clone, PartialEq)]
pub struct Batch(Vec<Action>);

impl Batch {
    /// Only parse() can construct a Batch, after enforcing both item payloads.
    pub(crate) fn is_click_text(&self) -> bool {
        matches!(
            self.items(),
            [Action::Click { .. }, Action::TextInput { .. }]
        )
    }

    pub(crate) fn items(&self) -> &[Action] {
        &self.0
    }
}

pub(crate) fn parse(value: &Value) -> Result<Batch, ToolError> {
    let invalid = |msg: String| ToolError::new(codes::INVALID_ACTION, msg);
    let items = value["actions"]
        .as_array()
        .filter(|a| (1..=MAX_ITEMS).contains(&a.len()))
        .ok_or_else(|| invalid(format!("batch.actions must contain 1..={MAX_ITEMS} items")))?;
    // Never admit pointers to the keyboard item allowlist. The sole exception
    // is a complete, ordered two-item recipe; no prefix/suffix or recursion.
    let click_text =
        matches!(items.as_slice(), [a,b] if a["kind"] == "click" && b["kind"] == "text_input");
    let mut actions = Vec::with_capacity(items.len());
    let mut total = 0;
    for (i, item) in items.iter().enumerate() {
        let reject = |reason: &str| invalid(format!("batch.actions[{i}]: {reason}"));
        // Check kind BEFORE calling the ordinary parser: never descend into another batch.
        match item["kind"].as_str() {
            Some("click") if click_text && i == 0 => {}
            Some("text_input" | "key_hold") => {}
            Some("key_chord")
                if item["modifiers"]
                    .as_array()
                    .is_some_and(|a| (1..=4).contains(&a.len())) => {}
            _ => {
                return Err(reject(
                    "expected native text_input, key_chord (1..4 modifiers), or Return/Tab tap",
                ))
            }
        }
        // Ordinary key parsing trims whitespace. Reject padded names here: the
        // idempotency ledger retains the *original* request, not normalized keys.
        if std::iter::once(&item["key"])
            .chain(item["modifiers"].as_array().into_iter().flatten())
            .filter_map(Value::as_str)
            .any(|name| name.trim() != name)
        {
            return Err(reject(
                "batch key names must not contain surrounding whitespace",
            ));
        }
        let action = parse_action(item).map_err(|e| reject(&e.message))?;
        match &action {
            Action::Click {
                button: MouseButton::Left,
                count: 1,
                ..
            } if click_text => {}
            Action::Click { .. } => return Err(reject("click_text requires one left click")),
            Action::TextInput { text } => {
                if text.is_empty()
                    || text
                        .chars()
                        .any(|c| c.is_control() || matches!(c, '\u{2028}' | '\u{2029}'))
                {
                    return Err(reject(
                        "batch text must be nonempty and single-line without control characters",
                    ));
                }
                total += text.chars().count();
                if total > TEXT_MAX_CHARS {
                    return Err(reject("combined text exceeds the batch character limit"));
                }
            }
            Action::KeyChord { modifiers, key } => {
                // Use native identities: aliases (e.g. cmd+meta) must not press the same key twice.
                let mut seen = HashSet::new();
                for name in modifiers.iter().chain(std::iter::once(key)) {
                    if !seen.insert(parse_key(name).map_err(|e| reject(&e.message))?) {
                        return Err(reject("duplicate physical key in chord"));
                    }
                }
            }
            Action::KeyHold {
                key,
                duration_ms: 0,
            } if matches!(key.as_str(), "enter" | "return" | "tab") => {}
            _ => {
                return Err(reject(
                    "only native text, chords, and zero-duration Return/Tab taps are allowed",
                ))
            }
        }
        actions.push(action);
    }
    Ok(Batch(actions))
}

/// Half-open indexes into the flat executor plan, including inter-scalar sleeps.
#[derive(Debug, Clone, PartialEq)]
pub(crate) struct Span {
    pub kind: &'static str,
    pub events: Range<usize>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum ItemOutcome {
    Dispatched,
    Partial,
    Skipped,
}

#[derive(Debug, Clone, Serialize)]
pub(crate) struct ItemReport {
    index: usize,
    kind: &'static str,
    input_outcome: ItemOutcome,
}

/// Classify forward dispatch only. Successful key releases during cleanup do not
/// complete a failed item or constitute execution of a later item.
pub(crate) fn report(spans: &[Span], cursor: usize, failed_inject: bool) -> Vec<ItemReport> {
    spans
        .iter()
        .enumerate()
        .map(|(index, item)| {
            let input_outcome = if cursor >= item.events.end {
                ItemOutcome::Dispatched
            } else if cursor > item.events.start || (failed_inject && cursor == item.events.start) {
                ItemOutcome::Partial
            } else {
                ItemOutcome::Skipped
            };
            ItemReport {
                index,
                kind: item.kind,
                input_outcome,
            }
        })
        .collect()
}

pub(crate) fn schema() -> Value {
    let text = json!({"type":"object", "required":["kind","text"], "additionalProperties":false, "properties":{
        "kind":{"const":"text_input"},"text":{"type":"string","minLength":1,"maxLength":TEXT_MAX_CHARS,"not":{"pattern":r"[\u0000-\u001f\u007f-\u009f\u2028\u2029]"}},"method":{"const":"native"}}});
    let click = json!({"type":"object", "required":["kind","position"], "additionalProperties":false, "properties":{
        "kind":{"const":"click"},"position":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0}},"button":{"const":"left"},"count":{"const":1}}});
    let keyboard = json!({"items": {"oneOf": [text,
        {"type":"object", "required":["kind","modifiers","key"], "additionalProperties":false, "properties":{
            "kind":{"const":"key_chord"},"key":{"type":"string","description":"One supported non-modifier key, with no surrounding whitespace"},"modifiers":{"type":"array","minItems":1,"maxItems":4,"uniqueItems":true,"items":{"enum":["ctrl","control","shift","alt","option","meta","cmd","command","win","super"]}}}},
        {"type":"object", "required":["kind","key","duration_ms"], "additionalProperties":false, "properties":{
            "kind":{"const":"key_hold"},"key":{"enum":["enter","return","tab"]},"duration_ms":{"const":0}}}
    ]}});
    // Keep object-valued 'items' (valid in both draft-07 and 2020-12). The
    // two 'contains' clauses enforce one of each even on older clients;
    // 2020-12 also checks order. parse() always enforces the exact tuple.
    let kind = |name: &str| json!({"properties":{"kind":{"const":name}}});
    let pair = json!({"minItems":2,"maxItems":2,"items":{"oneOf":[click,text]},
        "contains":kind("click"),"allOf":[{"prefixItems":[kind("click"),kind("text_input")]},{"contains":kind("text_input")}],
        "description":"Only when click_text is advertised in batch_recipes: exactly [one left single click, one nonempty single-line native text_input] in that order. Synthetic test fields only; never send sensitive text. The observed field, window and focus must not need rechecking after the click. Dispatch does not verify the recipient."
    });
    json!({
        "type": "object", "required": ["kind", "actions"], "additionalProperties": false,
        "description": "Use only a recipe advertised by computer_open. Fixed recipe on the latest observed surface; no intermediate images, decisions, or nesting. Stop on first failure. Dispatch is not proof of application success. Never reissue irreversible input with a fresh request_id after a lost/partial result: look up the original request.",
        "properties": {
            "kind": {"const": "batch"},
            "actions": {"type": "array", "minItems": 1, "maxItems": MAX_ITEMS,
                "description": "At most 4096 Unicode scalars across all native text items; use explicit Return/Tab taps in keyboard recipes, never control characters in text.",
                "oneOf": [keyboard,pair]
            }
        }
    })
}
