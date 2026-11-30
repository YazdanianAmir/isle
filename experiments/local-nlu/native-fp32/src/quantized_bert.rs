// SPDX-License-Identifier: GPL-3.0-or-later
//! Frozen MiniLM inference with Candle's GGUF and QMatMul primitives.
//! Operator order follows Candle 0.9.2 BERT (MIT/Apache-2.0), release commit
//! e53310dd1d313157da610d9b934fc392742c52ac. No custom numerical kernels.
use candle_core::{DType, Device, Tensor, D, quantized::{GgmlDType, QMatMul, QStorage, QTensor, gguf_file}};
use candle_nn::{Embedding, LayerNorm, Linear, Module, VarBuilder, ops::softmax};
use candle_transformers::models::bert::Config;
use std::{collections::HashMap, borrow::Cow, io::{Cursor, Seek, Write}};

pub type Result<T> = std::result::Result<T, Box<dyn std::error::Error + Send + Sync>>;
const CPU: Device = Device::Cpu;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Variant { F32, Q8, Q4 }
impl Variant {
    pub fn parse(s: &str) -> Result<Self> {
        match s { "f32-control" => Ok(Self::F32), "q8-0" => Ok(Self::Q8), "q4-0" => Ok(Self::Q4), _ => Err("unknown variant".into()) }
    }
    pub fn name(self) -> &'static str { match self { Self::F32 => "f32-control", Self::Q8 => "q8-0", Self::Q4 => "q4-0" } }
    fn dtype(self, name: &str, dims: &[usize]) -> GgmlDType {
        // Predeclared scope: 36 encoder matrices and the word table only.
        // Keep pooler/head, bias, norm, positions and segments FP32.
        if dims.len() == 2 && (name.starts_with("bert.encoder.") || name == "bert.embeddings.word_embeddings.weight") {
            match self { Self::F32 => GgmlDType::F32, Self::Q8 => GgmlDType::Q8_0, Self::Q4 => GgmlDType::Q4_0 }
        } else { GgmlDType::F32 }
    }
}

fn specs(c: &Config) -> Vec<(String, Vec<usize>)> {
    let h = c.hidden_size;
    let mut list = Vec::new();
    let mut add = |name: &str, dims: &[usize]| list.push((name.to_owned(), dims.to_vec()));
    add("bert.embeddings.word_embeddings.weight", &[c.vocab_size, h]);
    add("bert.embeddings.position_embeddings.weight", &[c.max_position_embeddings, h]);
    add("bert.embeddings.token_type_embeddings.weight", &[c.type_vocab_size, h]);
    for suffix in ["weight", "bias"] { add(&format!("bert.embeddings.LayerNorm.{suffix}"), &[h]); }
    for i in 0..c.num_hidden_layers {
        let prefix = format!("bert.encoder.layer.{i}");
        for (name, input, output) in [("attention.self.query", h, h), ("attention.self.key", h, h),
            ("attention.self.value", h, h), ("attention.output.dense", h, h),
            ("intermediate.dense", h, c.intermediate_size), ("output.dense", c.intermediate_size, h)] {
            add(&format!("{prefix}.{name}.weight"), &[output, input]);
            add(&format!("{prefix}.{name}.bias"), &[output]);
        }
        for name in ["attention.output.LayerNorm", "output.LayerNorm"] {
            for suffix in ["weight", "bias"] { add(&format!("{prefix}.{name}.{suffix}"), &[h]); }
        }
    }
    add("bert.pooler.dense.weight", &[h,h]); add("bert.pooler.dense.bias", &[h]);
    add("classifier.weight", &[18,h]); add("classifier.bias", &[18]);
    list.sort_by(|a,b| a.0.cmp(&b.0));
    list
}

pub fn convert<W: Write + Seek>(writer: &mut W, vb: VarBuilder, c: &Config, variant: Variant, source: &str) -> Result<()> {
    let mut tensors = Vec::new();
    for (name, dims) in specs(c) {
        let t = vb.get(dims.as_slice(), &name)?;
        let dtype = variant.dtype(&name, &dims);
        tensors.push((name, QTensor::quantize(&t, dtype)?));
    }
    let refs = tensors.iter().map(|(n,t)| (n.as_str(), t)).collect::<Vec<_>>();
    let metadata = [
        ("isle.schema", gguf_file::Value::String("isle-m12.2-v1".into())),
        ("isle.variant", gguf_file::Value::String(variant.name().into())),
        ("isle.source_sha256", gguf_file::Value::String(source.into())),
    ];
    let meta_refs = metadata.iter().map(|(n,v)| (*n,v)).collect::<Vec<_>>();
    gguf_file::write(writer, &meta_refs, &refs)?;
    Ok(())
}

struct Weights(HashMap<String, QTensor>);
impl Weights {
    fn load(bytes: Vec<u8>, c: &Config, variant: Variant, source: &str) -> Result<Self> {
        let mut reader = Cursor::new(bytes);
        let content = gguf_file::Content::read(&mut reader)?;
        for (key, expected) in [("isle.schema", "isle-m12.2-v1"), ("isle.variant", variant.name()), ("isle.source_sha256", source)] {
            if content.metadata.get(key).ok_or("missing GGUF metadata")?.to_string()?.as_str() != expected { return Err("GGUF provenance mismatch".into()); }
        }
        let expected = specs(c);
        if content.tensor_infos.len() != expected.len() { return Err("GGUF tensor count mismatch".into()); }
        let mut tensors = HashMap::new();
        for (name,dims) in expected {
            let info = content.tensor_infos.get(&name).ok_or("missing GGUF tensor")?;
            if info.shape.dims() != dims.as_slice() || info.ggml_dtype != variant.dtype(&name,&dims) { return Err(format!("GGUF tensor shape/precision mismatch: {name}").into()); }
            tensors.insert(name.clone(), content.tensor(&mut reader, &name, &CPU)?);
        }
        Ok(Self(tensors))
    }
    fn take(&mut self, n: &str) -> Result<QTensor> { self.0.remove(n).ok_or_else(|| format!("missing tensor: {n}").into()) }
    fn float(&mut self, n: &str) -> Result<Tensor> {
        let t = self.take(n)?;
        if t.dtype() != GgmlDType::F32 { return Err("expected F32 tensor".into()); }
        Ok(t.dequantize(&CPU)?)
    }
    fn linear(&mut self, n: &str) -> Result<Dense> {
        let t = self.take(&format!("{n}.weight"))?;
        let bias = self.float(&format!("{n}.bias"))?;
        if t.dtype() == GgmlDType::F32 {
            return Ok(Dense::Float(Linear::new(t.dequantize(&CPU)?, Some(bias))));
        }
        let weight = QMatMul::from_qtensor(t)?;
        if !matches!(&weight, QMatMul::QTensor(_)) { return Err("quantized matmul unexpectedly dequantized".into()); }
        Ok(Dense::Quant { weight, bias })
    }
    fn norm(&mut self, n: &str, eps: f64) -> Result<LayerNorm> {
        Ok(LayerNorm::new(self.float(&format!("{n}.weight"))?, self.float(&format!("{n}.bias"))?, eps))
    }
}
enum Dense { Float(Linear), Quant { weight: QMatMul, bias: Tensor } }
impl Dense {
    fn forward(&self, x: &Tensor) -> candle_core::Result<Tensor> {
        match self {
            Self::Float(linear) => linear.forward(x),
            Self::Quant { weight, bias } => weight.forward(&x.contiguous()?)?.broadcast_add(bias),
        }
    }
}

// Decode only requested rows. Candle's CPU QTensor::data borrows the underlying
// block storage; each row starts on a block boundary. No full-table dequantization.
fn gather(table: &QTensor, ids: &[u32]) -> Result<Tensor> {
    let (vocab,h) = table.shape().dims2()?;
    let dtype = table.dtype();
    if ids.is_empty() || h % dtype.block_size() != 0 { return Err("invalid embedding dimensions".into()); }
    let stride = h / dtype.block_size() * dtype.type_size();
    let data = table.data()?;
    if data.len() != vocab * stride { return Err("embedding storage mismatch".into()); }
    let mut rows = Vec::with_capacity(ids.len());
    for &id in ids {
        let i = id as usize;
        if i >= vocab { return Err("embedding id out of range".into()); }
        let storage = QStorage::from_data(Cow::Borrowed(&data[i*stride..(i+1)*stride]), &CPU, dtype)?;
        rows.push(QTensor::new(storage, (1,h))?.dequantize(&CPU)?);
    }
    Ok(Tensor::cat(&rows, 0)?.unsqueeze(0)?)
}

struct Layer { q: Dense, k: Dense, v: Dense, out: Dense, attn_norm: LayerNorm, up: Dense, down: Dense, out_norm: LayerNorm }
impl Layer {
    fn load(w: &mut Weights, i: usize, c: &Config) -> Result<Self> {
        let p = format!("bert.encoder.layer.{i}");
        let eps = c.layer_norm_eps;
        Ok(Self { q: w.linear(&format!("{p}.attention.self.query"))?, k: w.linear(&format!("{p}.attention.self.key"))?, v: w.linear(&format!("{p}.attention.self.value"))?,
            out: w.linear(&format!("{p}.attention.output.dense"))?, attn_norm: w.norm(&format!("{p}.attention.output.LayerNorm"),eps)?,
            up: w.linear(&format!("{p}.intermediate.dense"))?, down: w.linear(&format!("{p}.output.dense"))?, out_norm: w.norm(&format!("{p}.output.LayerNorm"),eps)? })
    }
    fn forward(&self, x: &Tensor, mask: &Tensor, heads: usize, width: usize) -> candle_core::Result<Tensor> {
        let (batch,seq,_) = x.dims3()?;
        let split = |t: Tensor| t.reshape((batch,seq,heads,width))?.transpose(1,2)?.contiguous();
        let q = split(self.q.forward(x)?)?;
        let k = split(self.k.forward(x)?)?;
        let v = split(self.v.forward(x)?)?;
        let scores = (q.matmul(&k.t()?)? / (width as f64).sqrt())?.broadcast_add(mask)?;
        let ctx = softmax(&scores,D::Minus1)?.matmul(&v)?.transpose(1,2)?.contiguous()?.flatten_from(D::Minus2)?;
        let y = self.attn_norm.forward(&(self.out.forward(&ctx)? + x)?)?;
        let ff = self.down.forward(&self.up.forward(&y)?.gelu_erf()?)?;
        self.out_norm.forward(&(ff + y)?)
    }
}

pub struct Model { word: QTensor, position: Embedding, segment: Embedding, norm: LayerNorm, layers: Vec<Layer>, pooler: Dense, head: Dense, heads: usize, width: usize }
impl Model {
    pub fn load(bytes: Vec<u8>, c: &Config, variant: Variant, source: &str) -> Result<Self> {
        // The exact config is separately hash-pinned; still reject unsupported topology.
        if c.hidden_size != 384 || c.num_attention_heads != 12 || c.num_hidden_layers != 6 || c.hidden_act != candle_transformers::models::bert::HiddenAct::Gelu { return Err("unexpected MiniLM topology".into()); }
        let mut w = Weights::load(bytes,c,variant,source)?;
        let h = c.hidden_size;
        let word = w.take("bert.embeddings.word_embeddings.weight")?;
        let position = Embedding::new(w.float("bert.embeddings.position_embeddings.weight")?,h);
        let segment = Embedding::new(w.float("bert.embeddings.token_type_embeddings.weight")?,h);
        let norm = w.norm("bert.embeddings.LayerNorm",c.layer_norm_eps)?;
        let layers = (0..c.num_hidden_layers).map(|i| Layer::load(&mut w,i,c)).collect::<Result<Vec<_>>>()?;
        let pooler = w.linear("bert.pooler.dense")?;
        let head = w.linear("classifier")?;
        if !w.0.is_empty() { return Err("unused GGUF tensors".into()); }
        Ok(Self { word,position,segment,norm,layers,pooler,head,heads:c.num_attention_heads,width:h/c.num_attention_heads })
    }
    pub fn logits(&self, ids: &[u32], types: &[u32], mask: &[u32]) -> Result<Tensor> {
        if ids.len() != types.len() || ids.len() != mask.len() || mask.iter().any(|&v| v != 1) || types.iter().any(|&v| v != 0) { return Err("expected unpadded single-sequence encoding".into()); }
        let pos = (0..ids.len() as u32).collect::<Vec<_>>();
        let t = Tensor::new(types,&CPU)?.unsqueeze(0)?;
        let word = gather(&self.word,ids)?;
        let x = (&word + self.segment.forward(&t)?)?.broadcast_add(&self.position.forward(&Tensor::new(pos.as_slice(),&CPU)?)?)?;
        let mut x = self.norm.forward(&x)?;
        // Single unpadded sequence: attention mask is all zero after expansion.
        let attn = Tensor::zeros((1,1,1,ids.len()),DType::F32,&CPU)?;
        for layer in &self.layers { x = layer.forward(&x,&attn,self.heads,self.width)?; }
        let first = x.narrow(1,0,1)?.squeeze(1)?;
        Ok(self.head.forward(&self.pooler.forward(&first)?.tanh()?)?.squeeze(0)?)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn gather_matches_full_dequantization() -> Result<()> {
        let x = Tensor::from_vec((0..96).map(|i| (i as f32 - 40.) / 17.).collect::<Vec<_>>(),(3,32),&CPU)?;
        for dtype in [GgmlDType::F32,GgmlDType::Q8_0,GgmlDType::Q4_0] {
            let q = QTensor::quantize(&x,dtype)?;
            let actual = gather(&q,&[2,0,2])?.squeeze(0)?.to_vec2::<f32>()?;
            let all = q.dequantize(&CPU)?.to_vec2::<f32>()?;
            assert_eq!(actual,vec![all[2].clone(),all[0].clone(),all[2].clone()]);
            assert!(gather(&q,&[3]).is_err());
        }
        Ok(())
    }
    #[test]
    fn gguf_roundtrip_and_matmul() -> Result<()> {
        let x = Tensor::from_vec((0..96).map(|i| (i as f32 - 40.) / 17.).collect::<Vec<_>>(),(3,32),&CPU)?;
        let input = Tensor::ones((1,2,32),DType::F32,&CPU)?;
        for dtype in [GgmlDType::F32,GgmlDType::Q8_0,GgmlDType::Q4_0] {
            let q = QTensor::quantize(&x,dtype)?;
            let mut cursor = Cursor::new(Vec::new());
            gguf_file::write(&mut cursor,&[],&[("test",&q)])?;
            cursor.set_position(0);
            let content = gguf_file::Content::read(&mut cursor)?;
            let loaded = content.tensor(&mut cursor,"test",&CPU)?;
            assert_eq!(loaded.dtype(),dtype);
            assert_eq!(loaded.shape().dims(), &[3,32]);
            assert_eq!(q.data()?.as_ref(),loaded.data()?.as_ref());
            let output = QMatMul::from_qtensor(loaded)?.forward(&input)?;
            assert_eq!(output.dims(), &[1,2,3]);
            assert!(output.flatten_all()?.to_vec1::<f32>()?.iter().all(|v| v.is_finite()));
        }
        Ok(())
    }
    #[test]
    fn frozen_scope() {
        let c = Config { hidden_size:384, intermediate_size:1536, num_hidden_layers:6, num_attention_heads:12, ..Config::default() };
        let s = specs(&c);
        assert_eq!(s.len(),105);
        assert_eq!(s.iter().filter(|(n,d)| Variant::Q8.dtype(n,d)==GgmlDType::Q8_0).count(),37);
    }
}
