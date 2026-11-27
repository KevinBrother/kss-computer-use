use super::*;

#[test]
fn marker_encoder_accepts_every_byte_alignment_and_preserves_sentinels() {
    let request = MarkerRequest::new(0x2345, 0xa1b2_c3d4).unwrap();
    for offset in 0..8 {
        let mut backing = [0xa5; 40];
        assert!(request.encode(&mut backing[offset..offset + 24]));
        let bytes = &backing[offset..offset + 24];
        assert_eq!(&bytes[..4], &[0; 4]); // libxcb owns final header.
        assert_eq!(&bytes[4..6], &0x2345u16.to_ne_bytes());
        assert_eq!(&bytes[6..8], &[0, 0]); // readonly/deletefalse + pad.
        assert_eq!(&bytes[8..12], &0xa1b2_c3d4u32.to_ne_bytes());
        assert_eq!(&bytes[12..20], &[0; 8]); // ANY + offset0.
        assert_eq!(&bytes[20..24], &1u32.to_ne_bytes());
        assert!(backing[..offset].iter().all(|b| *b == 0xa5));
        assert!(backing[offset + 24..].iter().all(|b| *b == 0xa5));
    }
}

#[test]
fn marker_encoder_rejects_zero_identity_and_wrong_size_without_writing() {
    assert!(MarkerRequest::new(0, 19).is_none());
    assert!(MarkerRequest::new(5, 0).is_none());
    let request = MarkerRequest::new(u16::MAX, u32::MAX).unwrap();
    for size in [0, 23, 25, 40] {
        let mut output = vec![0xa5; size];
        assert!(!request.encode(&mut output));
        assert!(output.iter().all(|b| *b == 0xa5));
    }
}

#[test]
fn marker_transport_is_aligned_and_fixed_metadata_is_reply_checked() {
    let scratch = AlignedBytes([0; 24]);
    assert_eq!(scratch.0.as_ptr() as usize % 4, 0);
    assert!(std::mem::align_of::<AlignedBytes>() >= 4);
    assert_eq!(std::mem::size_of::<AlignedBytes>(), 24);
    assert_eq!((PARTS, MINOR_OPCODE, CHECKED), (2, 59, 1));
    assert!(!<MarkerRequest as xcb::Request>::IS_VOID);
}
