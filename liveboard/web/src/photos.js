/* Menu photos live in assets/menu, named after the product ("Iced Latte" → iced-latte.webp).
   To add one, drop the file in; a product without a photo shows an icon instead. Credits: assets/CREDITS.md */
const files = import.meta.glob('./assets/menu/*.webp', { eager: true, import: 'default' });

export const photoOf = (product) => files[`./assets/menu/${product.toLowerCase().trim().replace(/[^a-z0-9]+/g, '-')}.webp`];
