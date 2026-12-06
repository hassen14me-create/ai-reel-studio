// make_images starts the images and returns at once: they take longer than an agent turn may last. When they are ready the agent is called again (event images_ready).
const r = $input.first().json;
if (Number(r.started) > 0) return [{ json: { start: true, order_id: r.id, shop_id: r.shop_id } }];
let reason = 'there is no open order';
if (r.id) {
  if (!['draft', 'card_shown'].includes(r.status)) reason = 'this order is already being made or finished';
  else if (Number(r.originals) === 0) reason = 'the shop has sent no photos for this order yet';
  else if (r.images_status === 'running') reason = 'the images are already being made; wait for the images_ready event';
  else if (r.has_images && !r.asked_again) reason = 'the images for this order are already made and the shop has not asked for different ones since: do not call make_images; use show_card with the images that exist (if show_card fails, say so plainly to the shop)';
  else if (r.has_images && Number(r.redo_count) >= 2) reason = 'the limit of 2 image regenerations for this order is used; offer the images already made';
  else if (Number(r.fal_today) + Number(r.originals) > Number(r.fal_cap)) reason = "the shop has used today's limit of image generations; tell the shop politely that more images can be made tomorrow, and do not call make_images again today";
}
return [{ json: { start: false, ok: false, reason } }];
