from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order, OrderItem, OrderStatus, Review, User


async def upsert_verified_review(
    session: AsyncSession,
    user: User,
    product_id: int,
    rating: int,
    text: str,
) -> Review:
    if rating not in range(1, 6):
        raise ValueError("Rating must be between 1 and 5")
    order_id = await session.scalar(
        select(Order.id)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .where(
            Order.user_id == user.id,
            Order.status == OrderStatus.DELIVERED,
            OrderItem.product_id == product_id,
        )
        .order_by(Order.id.desc())
        .limit(1)
    )
    if not order_id:
        raise PermissionError("Only verified buyers may review this product")
    review = await session.scalar(
        select(Review)
        .where(Review.user_id == user.id, Review.product_id == product_id)
        .with_for_update()
    )
    if review:
        review.rating = rating
        review.text = text[:1000]
        review.visible = True
        return review
    review = Review(
        user_id=user.id,
        product_id=product_id,
        order_id=order_id,
        rating=rating,
        text=text[:1000],
    )
    session.add(review)
    return review
