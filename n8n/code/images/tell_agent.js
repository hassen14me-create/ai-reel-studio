const r = $input.first().json;
return [{ json: {
  shop_id: r.shop_id, order_id: r.id, text: '', photos: [], button: null, event: r.images_status === 'ready' ? 'images_ready' : 'images_failed',
  note: r.images_status === 'ready' ? null : 'the images could not be made; tell the shop plainly and offer to try again',
} }];
