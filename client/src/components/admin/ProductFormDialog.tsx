import React, { useState, useEffect, useRef } from 'react';
import {
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  TextField,
  FormControl,
  InputLabel,
  Select,
  MenuItem,
  OutlinedInput,
  Checkbox,
  ListItemText,
  Switch,
  Typography,
  Box,
  Button,
  Grid2,
  Chip,
  Autocomplete,
  CircularProgress,
  Alert
} from '@mui/material';
import { CloudUpload as CloudUploadIcon, Image as ImageIcon } from '@mui/icons-material';
import { Product } from '../../types/Product';
import { ProductService } from '../../services/ProductService';

const CATEGORIES = ['Casual', 'Winter', 'Formal', 'Sports'];
const SIZES = ['S', 'M', 'L', 'XL'];

const normalizeTags = (tags: string[]) =>
  Array.from(
    new Set(
      tags
        .map((t) => t.trim().toLowerCase().replace(/\s+/g, '-'))
        .filter(Boolean)
    )
  );

interface ProductFormDialogProps {
  open: boolean;
  product: Product | null;
  availableTags?: string[];
  loading: boolean;
  onClose: () => void;
  onSave: (formData: Omit<Product, 'productId'>) => Promise<void>;
}

export const ProductFormDialog: React.FC<ProductFormDialogProps> = ({
  open,
  product,
  availableTags = [],
  loading,
  onClose,
  onSave
}) => {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [formData, setFormData] = useState({
    name: '',
    description: '',
    price: '',
    category: 'Casual',
    sizes: ['M'] as string[],
    tags: [] as string[],
    inStock: true,
    image: ''
  });
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [imagePreview, setImagePreview] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  useEffect(() => {
    setPendingFile(null);
    setUploadError(null);
    setUploading(false);
    setFormData(
      product
        ? {
            name: product.name,
            description: product.description,
            price: String(product.price),
            category: product.category || 'Casual',
            sizes: product.sizes?.length ? product.sizes : ['M'],
            tags: product.tags || [],
            inStock: product.inStock,
            image: product.image || ''
          }
        : {
            name: '',
            description: '',
            price: '',
            category: 'Casual',
            sizes: ['M'],
            tags: [],
            inStock: true,
            image: ''
          }
    );
  }, [product, open]);

  useEffect(() => {
    if (!pendingFile) {
      setImagePreview(product?.image || '');
      return;
    }
    const url = URL.createObjectURL(pendingFile);
    setImagePreview(url);
    return () => URL.revokeObjectURL(url);
  }, [pendingFile, product]);

  useEffect(() => {
    if (!open) return;
    const onPaste = (e: ClipboardEvent) => {
      const imageItem = Array.from(e.clipboardData?.items || []).find((i) => i.type.startsWith('image/'));
      const file = imageItem?.getAsFile();
      if (file) {
        e.preventDefault();
        setUploadError(null);
        setPendingFile(file);
      }
    };
    window.addEventListener('paste', onPaste);
    return () => window.removeEventListener('paste', onPaste);
  }, [open]);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (!file.type.startsWith('image/')) {
      setUploadError('Please select a valid image file (JPEG, PNG, WebP, or GIF).');
      return;
    }
    setUploadError(null);
    setPendingFile(file);
  };

  const handleSubmit = async () => {
    const priceNum = parseFloat(formData.price);
    if (!formData.name.trim() || !formData.description.trim() || isNaN(priceNum) || priceNum <= 0) {
      return;
    }

    let image = formData.image.trim();
    if (pendingFile) {
      setUploadError(null);
      setUploading(true);
      try {
        image = await ProductService.uploadProductImage(pendingFile);
      } catch (err: any) {
        setUploadError(err?.response?.data?.detail || err?.message || 'Failed to upload image.');
        setUploading(false);
        return;
      }
      setUploading(false);
    }

    if (!image) {
      setUploadError('Please upload or paste a product photo.');
      return;
    }

    await onSave({
      name: formData.name.trim(),
      description: formData.description.trim(),
      price: priceNum,
      category: formData.category,
      sizes: formData.sizes,
      tags: normalizeTags(formData.tags),
      inStock: formData.inStock,
      image
    });
  };

  const hasPhoto = Boolean(pendingFile || formData.image);
  const busy = loading || uploading;

  return (
    <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle sx={{ fontWeight: 'bold', color: 'primary.main' }}>
        {product ? `Edit Product #${product.productId}` : 'Add New Product'}
      </DialogTitle>
      <DialogContent dividers>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2.5, pt: 1 }}>
          <TextField
            label="Product Name *"
            fullWidth
            value={formData.name}
            onChange={(e) => setFormData({ ...formData, name: e.target.value })}
          />

          <Grid2 container spacing={2}>
            <Grid2 size={{ xs: 12, sm: 6 }}>
              <TextField
                label="Price ($) *"
                type="number"
                fullWidth
                inputProps={{ step: '0.01', min: '0.01' }}
                value={formData.price}
                onChange={(e) => setFormData({ ...formData, price: e.target.value })}
              />
            </Grid2>
            <Grid2 size={{ xs: 12, sm: 6 }}>
              <FormControl fullWidth>
                <InputLabel>Category</InputLabel>
                <Select
                  value={formData.category}
                  label="Category"
                  onChange={(e) => setFormData({ ...formData, category: e.target.value })}
                >
                  {CATEGORIES.map((cat) => (
                    <MenuItem key={cat} value={cat}>{cat}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid2>
          </Grid2>

          <FormControl fullWidth>
            <InputLabel>Available Sizes</InputLabel>
            <Select
              multiple
              value={formData.sizes}
              onChange={(e) => {
                const val = typeof e.target.value === 'string' ? e.target.value.split(',') : e.target.value;
                setFormData({ ...formData, sizes: val });
              }}
              input={<OutlinedInput label="Available Sizes" />}
              renderValue={(selected) => (
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                  {selected.map((val) => (
                    <Chip key={val} label={val} size="small" />
                  ))}
                </Box>
              )}
            >
              {SIZES.map((size) => (
                <MenuItem key={size} value={size}>
                  <Checkbox checked={formData.sizes.indexOf(size) > -1} />
                  <ListItemText primary={size} />
                </MenuItem>
              ))}
            </Select>
          </FormControl>

          <Autocomplete
            multiple
            freeSolo
            options={availableTags}
            value={formData.tags}
            onChange={(_, newValue) => setFormData({ ...formData, tags: normalizeTags(newValue) })}
            renderTags={(value, getTagProps) =>
              value.map((option, index) => {
                const { key, ...tagProps } = getTagProps({ index });
                return <Chip key={key} label={option} size="small" {...tagProps} />;
              })
            }
            renderInput={(params) => (
              <TextField
                {...params}
                label="Tags"
                placeholder="Select or type a tag and press Enter"
                helperText="Used for personalized sock recommendations (lowercase, hyphenated)."
              />
            )}
          />

          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
            {imagePreview ? (
              <Box
                component="img"
                src={imagePreview}
                alt="Preview"
                sx={{ width: 80, height: 80, objectFit: 'cover', borderRadius: 2, border: '1px solid #ccc' }}
              />
            ) : (
              <Box
                sx={{
                  width: 80,
                  height: 80,
                  borderRadius: 2,
                  border: '1px dashed #ccc',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: 'text.disabled'
                }}
              >
                <ImageIcon fontSize="large" />
              </Box>
            )}
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.75 }}>
              <input
                ref={fileInputRef}
                type="file"
                accept="image/jpeg,image/png,image/webp,image/gif"
                style={{ display: 'none' }}
                onChange={handleFileChange}
              />
              <Button
                variant="outlined"
                startIcon={<CloudUploadIcon />}
                onClick={() => fileInputRef.current?.click()}
                disabled={busy}
                sx={{ alignSelf: 'flex-start' }}
              >
                {hasPhoto ? 'Change Photo' : 'Upload Photo'}
              </Button>
              <Typography variant="caption" color="text.secondary">
                Upload an image or paste from clipboard (Ctrl+V / ⌘V).
              </Typography>
            </Box>
          </Box>

          {uploadError && (
            <Alert severity="error" onClose={() => setUploadError(null)}>
              {uploadError}
            </Alert>
          )}

          <TextField
            label="Description *"
            multiline
            rows={3}
            fullWidth
            value={formData.description}
            onChange={(e) => setFormData({ ...formData, description: e.target.value })}
          />

          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <Switch
              checked={formData.inStock}
              onChange={(e) => setFormData({ ...formData, inStock: e.target.checked })}
              color="success"
            />
            <Typography variant="body1" sx={{ fontWeight: 500 }}>
              {formData.inStock ? 'In Stock (Available for purchase)' : 'Out of Stock'}
            </Typography>
          </Box>
        </Box>
      </DialogContent>
      <DialogActions sx={{ p: 2 }}>
        <Button onClick={onClose} color="inherit" disabled={busy}>
          Cancel
        </Button>
        <Button
          onClick={handleSubmit}
          variant="contained"
          color="primary"
          disabled={busy || !hasPhoto}
        >
          {busy ? <CircularProgress size={24} color="inherit" /> : 'Save Product'}
        </Button>
      </DialogActions>
    </Dialog>
  );
};

export default ProductFormDialog;
