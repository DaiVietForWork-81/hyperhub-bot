//! Hashing Benchmarks for orbit_bot_rust
//! Run: cargo bench --features hashing --bench hashing_bench

use criterion::{black_box, criterion_group, criterion_main, Criterion, BenchmarkId};
use orbit_bot_rust::{hash_sha256, hash_blake3};

fn bench_hashing(c: &mut Criterion) {
    let mut group = c.benchmark_group("hashing");
    
    let input_sizes = vec![
        ("small", "hello world"),
        ("medium", &"x".repeat(1024)),
        ("large", &"x".repeat(1024 * 1024)), // 1MB
    ];
    
    for (name, input) in input_sizes {
        group.bench_with_input(BenchmarkId::new("sha256", name), input, |b, input| {
            b.iter(|| {
                let _ = hash_sha256(black_box(input), true);
            });
        });
        
        group.bench_with_input(BenchmarkId::new("blake3", name), input, |b, input| {
            b.iter(|| {
                let _ = hash_blake3(black_box(input), true);
            });
        });
    }
    
    group.finish();
}

fn bench_hashing_hex_vs_raw(c: &mut Criterion) {
    let mut group = c.benchmark_group("hashing_format");
    let input = "test input for hashing benchmark";
    
    group.bench_function("sha256_hex", |b| {
        b.iter(|| {
            let _ = hash_sha256(black_box(input), true);
        });
    });
    
    group.bench_function("sha256_raw", |b| {
        b.iter(|| {
            let _ = hash_sha256(black_box(input), false);
        });
    });
    
    group.bench_function("blake3_hex", |b| {
        b.iter(|| {
            let _ = hash_blake3(black_box(input), true);
        });
    });
    
    group.bench_function("blake3_raw", |b| {
        b.iter(|| {
            let _ = hash_blake3(black_box(input), false);
        });
    });
    
    group.finish();
}

criterion_group!(benches, bench_hashing, bench_hashing_hex_vs_raw);
criterion_main!(benches);