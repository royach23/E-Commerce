import { Button, Card, CardActions, CardContent, CardMedia, Typography } from "@mui/material";
import React from "react";
import { useNavigate } from "react-router-dom";
import { useCart } from "../../contexts/CartContext";
import { Product } from "../../types/Product";

interface ProductCardProps {
  product: Product;
}

const ProductCard: React.FC<ProductCardProps> = ({ product }) => {
  const { dispatch } = useCart();

  const handleAddToCart = () => {
    dispatch({
      type: "ADD_TO_CART",
      payload: {
        ...product,
        quantity: 1,
        size: "M",
      },
    });
  };

  const navigate = useNavigate();

  return (
    <Card
      sx={{
        backgroundColor: "primary.light",
        color: "primary",
        padding: 1,
        width: "325px",
        height: "100%",
        minHeight: "400px",
        display: "flex",
        flexDirection: "column",
      }}
    >
      <CardMedia
        component="img"
        height="250"
        image={product.image}
        alt={product.name}
        onClick={() => navigate(`/product/${product.productId}`)}
        sx={{ cursor: "pointer", borderRadius: 1, flexShrink: 0 }}
      />
      <CardContent
        onClick={() => navigate(`/product/${product.productId}`)}
        sx={{
          cursor: "pointer",
          pb: 0,
          flexGrow: 1,
          display: "flex",
          flexDirection: "column",
        }}
      >
        <Typography gutterBottom variant="h5" fontWeight={"bold"} color="primary">
          {product.name}
        </Typography>
        <Typography variant="body2" color="primary" sx={{ mb: 1 }}>
          {product.description}
        </Typography>
        <Typography variant="h6" color="primary" sx={{ mt: "auto" }}>
          ${product.price.toFixed(2)}
        </Typography>
      </CardContent>
      <CardActions>
        <Button
          size="large"
          color="primary"
          sx={{ fontWeight: "bold", fontSize: "20px" }}
          onClick={handleAddToCart}
          disabled={!product.inStock}
        >
          {product.inStock ? "Add to Cart" : "Out of Stock"}
        </Button>
      </CardActions>
    </Card>
  );
};

export default ProductCard;
