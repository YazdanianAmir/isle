// SPDX-License-Identifier: GPL-3.0-or-later
//! In-process API for the accepted FP32 and Q8_0 classifier implementations.
//! No implicit model selection, conversion, fallback, or remote loading.
#[allow(dead_code)]
#[path = "main.rs"]
mod fp32;
#[allow(dead_code)]
#[path = "bin/isle-nlu-quant.rs"]
mod quant;
use serde_json::Value;
use std::path::Path;

pub type Result<T> = std::result::Result<T, Box<dyn std::error::Error + Send + Sync>>;
pub const Q8_SHA256: &str = "dcc483af4926928be1bd1f4e5e90a57d22cafb8ded98a2e713441fa289b103a1";

/// The same thread configuration and dequantization restrictions as M12.
pub fn initialize() -> Result<()> {
    for key in ["RAYON_NUM_THREADS", "CANDLE_NUM_THREADS"] {
        if std::env::var(key).ok().as_deref() != Some("1") {
            return Err(format!("set {key}=1").into());
        }
    }
    for key in ["CANDLE_DEQUANTIZE_ALL", "CANDLE_DEQUANTIZE_ALL_F16"] {
        if std::env::var(key).is_ok_and(|s| !s.is_empty() && s != "0") {
            return Err("dequantization override is not allowed".into());
        }
    }
    tokenizers::utils::parallelism::set_parallelism(false);
    rayon::ThreadPoolBuilder::new().num_threads(1).build_global()?;
    Ok(())
}

pub const Q8_SIMD_BUILD: bool = cfg!(all(target_arch = "x86_64", target_feature = "avx2", target_feature = "fma", target_feature = "f16c"));

enum Backend { Fp32(fp32::Classifier), Q8(quant::Classifier) }
pub struct Classifier(Backend);
impl Classifier {
    pub fn fp32(checkpoint: &Path) -> Result<Self> {
        Ok(Self(Backend::Fp32(fp32::Classifier::load(checkpoint)?)))
    }
    pub fn q8(checkpoint: &Path, gguf: &Path) -> Result<Self> {
        if !Q8_SIMD_BUILD {
            return Err("Q8_0 experiment requires an AVX2/FMA/F16C-enabled build; no fallback".into());
        }
        Ok(Self(Backend::Q8(quant::Classifier::load(checkpoint, gguf, Q8_SHA256, quant::Variant::Q8)?)))
    }
    pub fn predict(&self, text: &str) -> Result<Value> {
        match &self.0 { Backend::Fp32(c) => c.predict(text), Backend::Q8(c) => c.predict(text) }
    }
    pub fn threshold(&self) -> f64 {
        match &self.0 { Backend::Fp32(c) => c.threshold, Backend::Q8(c) => c.threshold }
    }
}
