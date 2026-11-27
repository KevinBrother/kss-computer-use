//! Conditional recovery characterization, not a production source-copy receipt.
//! Model::pivot copies the complete Keyboard (map/controls) between operations.
//! No clean/proof flag, source contract, or alternate recovery policy is supplied.
use super::*;

const SOURCE_KEY: u8 = 43; // Occupied, action-free; distinct from OTHER/FIRST/SECOND.

fn installed_lease() -> (Model, BTreeMap<u16, Keyboard>, journal::NativeLease) {
    let mut model = Model::new(TARGET);
    let before = model.keyboards.clone();
    model
        .install(SYMBOL)
        .expect("real prepare/install must confirm");
    assert_writes(&model, &THREE_WRITES[..1]);
    assert_eq!(model.leases.len(), 1);
    let owned = model.leases[0].clone();
    assert_eq!(owned.policy.keycode, FIRST);
    assert_retained(&model, &owned, journal::Phase::InstalledConfirmed);
    (model, before, owned)
}

fn new_two_group_map(keyboard: &mut Keyboard) {
    // OTHER has actions: leave that entire definition alone. This ordinary
    // occupied key has two ONE_LEVEL groups and no action array to resize.
    let other_before = keyboard.keys[&OTHER].clone();
    let source = keyboard.keys.get_mut(&SOURCE_KEY).unwrap();
    assert_eq!(source.group_info, 1);
    assert_eq!(source.types, [0; 4]);
    assert_eq!(source.width, 1);
    assert_eq!(source.symbols, vec![0x78]);
    assert!(source.actions.is_empty());
    assert!(!source.has_effects() && !source.is_modifier());
    source.group_info = 2;
    source.symbols = vec![0x78, 0x79];
    assert_eq!(source.types[..2], [0, 0]);
    assert_eq!(source.width, 1);
    assert_eq!(
        source.symbols.len(),
        usize::from(source.group_info & 15) * usize::from(source.width)
    );
    assert!(
        source.actions.is_empty(),
        "no action array: no per-symbol action geometry"
    );
    assert_eq!(keyboard.keys[&OTHER], other_before);
    keyboard.num_groups = 2;
    assert_eq!(
        keyboard.keys.values().map(|d| d.group_info & 15).max(),
        Some(keyboard.num_groups)
    );
}

fn qualify_restore(model: &mut Model, owned: &journal::NativeLease, original: &Definition) {
    assert_eq!(model.active, PHYSICAL);
    assert_retained(model, owned, journal::Phase::InstalledConfirmed);
    assert_eq!(model.identities, owned.identities);
    let state = model.observe().expect("complete captured State");
    journal::check_installed(owned, Model::view(&state))
        .expect("original per-key ownership checks must allow this restore");
    model.require_one_level(&state).unwrap();
    let groups = Model::group_observations(&state).unwrap();
    for id in [TARGET, MASTER] {
        let map = state.maps.iter().find(|map| map.device_id == id).unwrap();
        let slot = map
            .rows
            .iter()
            .position(|row| row.keycode == FIRST)
            .unwrap();
        let observed = groups.devices.iter().find(|d| d.device_id == id).unwrap();
        assert_eq!(
            observed.groups_by_key[usize::from(FIRST - RANGE.0)],
            map.definitions[slot].group_info & 15,
            "the same State must have consistent leased-key definitions/groups"
        );
        assert!(!map.rows[slot].is_pressed);
    }
    let targets = model.targets(&state).unwrap();
    assert_eq!(
        Some(target_identity::verify(&targets).unwrap()),
        owned.input_target()
    );
    let request = target_identity::request(MutationKind::RestoreFull, &targets, FIRST).unwrap();
    journal::map_groups::preflight_full(
        &request,
        &original.guarded_restoration(),
        Model::group_observations(&state),
    )
    .expect(
        "new RestoreFull N=B=A and actual payload must pass before old evidence reconciliation",
    );
}

fn assert_old_master_projection_refusal(
    model: &Model,
    owned: &journal::NativeLease,
    result: &Result<()>,
    before_attempt: &BTreeMap<u16, Keyboard>,
    observations: usize,
) {
    let error = result
        .as_ref()
        .expect_err("unexplained master groups must retain this lease");
    assert_eq!(error.code, "input_failed");
    assert_eq!(
        error.message,
        format!(
            "native mapping group observation unknown: unexplained target/master group projection on device {MASTER} for Install key {FIRST}"
        ),
        "baseline must reach the existing full-record reconcile, not an earlier refusal"
    );
    assert_eq!(model.observe_count, observations + 1);
    assert_writes(model, &THREE_WRITES[..1]);
    assert_retained(model, owned, journal::Phase::InstalledConfirmed);
    assert_eq!(&model.keyboards, before_attempt);
}

#[test]
fn source_copy_clean_physical_new_groups_completes_owned_target_recovery() {
    let (mut model, before, owned) = installed_lease();
    let original = before[&TARGET].keys[&FIRST].clone();
    let target_installed = model.keyboards[&TARGET].clone();
    new_two_group_map(model.keyboards.get_mut(&PHYSICAL).unwrap());
    assert_eq!(model.keyboards[&PHYSICAL].keys[&FIRST], original);
    assert_eq!(
        model.keyboards[&PHYSICAL].keys[&SECOND],
        before[&PHYSICAL].keys[&SECOND]
    );
    // Conditional clean P: no lease or native write targeted P; its owned-key
    // value is original. This fixture fact is not passed into product policy.
    model.pivot(PHYSICAL);
    assert_eq!(model.keyboards[&TARGET], target_installed);
    assert_eq!(model.keyboards[&MASTER], model.keyboards[&PHYSICAL]);
    assert_eq!(model.keyboards[&MASTER].num_groups, 2);
    let new_master = model.keyboards[&MASTER].clone();
    let new_physical = model.keyboards[&PHYSICAL].clone();
    qualify_restore(&mut model, &owned, &original);
    let before_attempt = model.keyboards.clone();
    let observations = model.observe_count;
    let result = journal::restore(&mut model, 0);
    if result.is_err() {
        assert_old_master_projection_refusal(
            &model,
            &owned,
            &result,
            &before_attempt,
            observations,
        );
    }
    result.expect("conditional clean P-to-M new groups copy must complete owned target recovery");
    assert!(
        model.leases.is_empty(),
        "retire the actual lease only after recovery"
    );
    assert_eq!(model.keyboards[&TARGET], before[&TARGET]);
    assert_eq!(model.keyboards[&MASTER], new_master);
    assert_eq!(model.keyboards[&PHYSICAL], new_physical);
    assert_writes(&model, &THREE_WRITES);
}

#[test]
fn source_copy_unexplained_master_groups_without_coherent_physical_stays_retained() {
    let (mut model, before, owned) = installed_lease();
    let original = before[&TARGET].keys[&FIRST].clone();
    model.pivot(PHYSICAL);
    // An unexplained external change AFTER the ordinary source-copy changes M
    // only. N=2 is canonical but P still has one group: no coherent new P copy.
    new_two_group_map(model.keyboards.get_mut(&MASTER).unwrap());
    assert_eq!(model.keyboards[&PHYSICAL], before[&PHYSICAL]);
    assert_eq!(model.keyboards[&MASTER].keys[&FIRST], original);
    assert_ne!(model.keyboards[&MASTER], model.keyboards[&PHYSICAL]);
    qualify_restore(&mut model, &owned, &original);
    let before_attempt = model.keyboards.clone();
    for _ in 0..2 {
        let observations = model.observe_count;
        let result = journal::restore(&mut model, 0);
        assert_old_master_projection_refusal(
            &model,
            &owned,
            &result,
            &before_attempt,
            observations,
        );
    }
}
