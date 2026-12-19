//! Crypto Benchmarks for orbit_bot_rust
//! Run: cargo bench --features crypto --bench crypto_bench

use criterion::{black_box, criterion_group, criterion_main, Criterion, BenchmarkId};
use orbit_bot_rust::{encrypt_aes256gcm, decrypt_aes256gcm};

fn bench_crypto(c: &mut Criterion) {
    let mut group = c.benchmark_group("crypto_aes256gcm");
    
    let key = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    
    let input_sizes = vec![
        ("small", "hello"),
        ("medium", &"x".repeat(1024)),
        ("large", &"x".repeat(1024 * 100)), // 100KB
    ];
    
    for (name, input) in input_sizes {
        // Benchmark encryption
        group.bench_with_input(BenchmarkId::new("encrypt", name), input, |b, input| {
            b.iter(|| {
                let _ = encrypt_aes256gcm(black_box(input), black_box(key));
            });
        });
        
        // Benchmark decryption (need to encrypt first)
        let encrypted = encrypt_aes256gcm(input, key).expect("encrypt failed");
        group.bench_with_input(BenchmarkId::new("decrypt", name), &encrypted, |b, encrypted| {
            b.iter(|| {
                let _ = decrypt_aes256gcm(black_box(encrypted), black_box(key));
            });
        });
        
        // Benchmark roundtrip
        group.bench_with_input(BenchmarkId::new("roundtrip", name), input, |b, input| {
            b.iter(|| {
                let encrypted = encrypt_aes256gcm(black_box(input), black_box(key)).unwrap();
                let _ = decrypt_aes256gcm(black_box(&encrypted), black_box(key));
            });
        });
    }
    
    group.finish();
}

fn bench_crypto_key_variations(c: &mut Criterion) {
    let mut group = c.benchmark_group("crypto_keys");
    let input = "test data for crypto benchmark";
    
    let keys = vec![
        ("zeros", "0000000000000000000000000000000000000000000000000000000000000000"),
        ("ones", "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"),
        ("pattern", "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"),
        ("random", "a1b2c3d4e5f67890a1b2c3d4e5f67890a1b2c3d4e5f67890a1b2c3d4e5f67890"),
    ];
    
    for (name, key) in keys {
        group.bench_with_input(BenchmarkId::new("encrypt", name), key, |b, key| {
            b.iter(|| {
                let _ = encrypt_aes256gcm(black_box(input), black_box(key));
            });
        });
        
        let encrypted = encrypt_aes256gcm(input, key).unwrap();
        group.bench_with_input(BenchmarkId::new("decrypt", name), key, |b, key| {
            b.iter(|| {
                let _ = decrypt_aes256gcm(black_box(&encrypted), black_box(key));
            });
        });
    }
    
    group.finish();
}

criterion_group!(benches, bench_crypto, bench_crypto_key_variations);
criterion_main!(benches);