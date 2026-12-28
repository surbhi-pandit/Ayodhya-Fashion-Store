from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import api_views, customer_views, dashboard_views, pwa_views, seller_views, support_chat_views, views

app_name = 'store'

urlpatterns = [
    # PWA Root Endpoints (root scope required for Android Chrome installability)
    path('sw.js', pwa_views.service_worker, name='service_worker'),
    path('manifest.json', pwa_views.web_manifest, name='web_manifest'),
    path('offline/', pwa_views.offline_page, name='offline_page'),
    path('favicon.ico', pwa_views.favicon, name='favicon'),

    # Storefront & Catalog
    path('', views.home, name='home'),
    path('shop/', views.catalog, name='catalog'),
    path('ai-finder/', views.ai_finder, name='ai_finder'),
    path('product/<slug:slug>/', views.product_detail, name='product_detail'),
    path('location/pincode/', views.set_location_pincode, name='set_location_pincode'),

    # Cart & Wishlist
    path('cart/', views.cart_detail, name='cart_detail'),
    path('cart/add/<int:product_id>/', views.cart_add, name='cart_add'),
    path('cart/update/<int:product_id>/', views.cart_update, name='cart_update'),
    path('cart/remove/<int:product_id>/', views.cart_remove, name='cart_remove'),
    path('cart/promo/', views.cart_apply_promo, name='cart_apply_promo'),
    path('cart/delivery/', views.cart_set_delivery, name='cart_set_delivery'),
    path('wishlist/', views.wishlist_view, name='wishlist'),
    path('wishlist/toggle/<int:product_id>/', views.wishlist_toggle, name='wishlist_toggle'),
    path('wishlist/move-to-cart/<int:product_id>/', views.wishlist_move_to_cart, name='wishlist_move_to_cart'),

    # Checkout, Gateways & Orders
    path('checkout/', views.checkout, name='checkout'),
    path('payment/upi/<str:order_number>/', views.upi_payment, name='upi_payment'),
    path('payment/razorpay/<str:order_number>/', views.razorpay_sandbox, name='razorpay_sandbox'),
    path('order/success/<str:order_number>/', views.order_success, name='order_success'),
    path('orders/', views.orders_hub, name='orders'),
    path('orders/<str:order_number>/', views.order_detail, name='order_detail'),
    path('orders/<str:order_number>/cancel/', views.order_cancel, name='order_cancel'),
    path('orders/<str:order_number>/return/', views.order_return, name='order_return'),
    path('orders/<str:order_number>/invoice.pdf', views.order_invoice_pdf, name='order_invoice_pdf'),
    path('newsletter/', views.newsletter_subscribe, name='newsletter_subscribe'),

    # Auth, Password Reset, Profile, Addresses & Rewards
    path('account/register/', views.register_view, name='register'),
    path('account/register/seller/', views.seller_register_view, name='seller_register'),
    path('account/login/', views.login_view, name='login'),
    path('account/logout/', views.logout_view, name='logout'),
    path('account/profile/', views.profile_view, name='profile'),
    path('account/rewards/', views.rewards_view, name='rewards'),
    path('account/addresses/', views.address_list, name='addresses'),
    path('account/addresses/edit/<int:address_id>/', views.address_edit, name='address_edit'),
    path('account/addresses/delete/<int:address_id>/', views.address_delete, name='address_delete'),
    path('account/addresses/default/<int:address_id>/', views.address_set_default, name='address_set_default'),
    path(
        'account/password-reset/',
        auth_views.PasswordResetView.as_view(
            template_name='store/password_reset_form.html',
            email_template_name='store/password_reset_email.txt',
            success_url=reverse_lazy('store:password_reset_done'),
        ),
        name='password_reset',
    ),
    path(
        'account/password-reset/done/',
        auth_views.PasswordResetDoneView.as_view(template_name='store/password_reset_done.html'),
        name='password_reset_done',
    ),
    path(
        'account/reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(
            template_name='store/password_reset_confirm.html',
            success_url=reverse_lazy('store:password_reset_complete'),
        ),
        name='password_reset_confirm',
    ),
    path(
        'account/reset/done/',
        auth_views.PasswordResetCompleteView.as_view(template_name='store/password_reset_complete.html'),
        name='password_reset_complete',
    ),

    # REST API Endpoints
    path('api/products/', api_views.api_products, name='api_products'),
    path('api/products/<slug:slug>/', api_views.api_product_detail, name='api_product_detail'),
    path('api/search-suggest/', api_views.api_search_suggest, name='api_search_suggest'),
    path('api/check-pincode/', api_views.api_check_pincode, name='api_check_pincode'),
    path('api/cart/', api_views.api_cart_summary, name='api_cart_summary'),
    path('api/wishlist/', api_views.api_wishlist_summary, name='api_wishlist_summary'),
    path('api/orders/<str:order_number>/', api_views.api_order_status, name='api_order_status'),

    # RAG AI Customer Support Chatbot Proxy (session-isolated & CSRF-protected)
    path('api/support-chat/', support_chat_views.support_chat_send, name='support_chat_send'),
    path('api/support-chat/history/', support_chat_views.support_chat_history, name='support_chat_history'),
    path('api/support-chat/health/', support_chat_views.support_chat_health, name='support_chat_health'),

    # Saved Address APIs
    path('api/addresses/', api_views.api_addresses, name='api_addresses'),
    path('api/addresses/<int:address_id>/', api_views.api_address_detail, name='api_address_detail'),
    path('api/addresses/<int:address_id>/update/', api_views.api_address_update, name='api_address_update'),
    path('api/addresses/<int:address_id>/delete/', api_views.api_address_delete, name='api_address_delete'),
    path('api/addresses/<int:address_id>/default/', api_views.api_address_set_default, name='api_address_set_default'),
    path('api/addresses/<int:address_id>/select/', api_views.api_address_select, name='api_address_select'),

    # Role-Based Dashboards
    path('admin-dashboard/', dashboard_views.admin_dashboard, name='admin_dashboard_rbac'),
    path('admin-dashboard/sellers/', dashboard_views.admin_sellers_list, name='admin_sellers_list'),
    path('admin-dashboard/sellers/<int:seller_id>/', dashboard_views.admin_seller_detail, name='admin_seller_detail'),
    path('admin-dashboard/sellers/<int:seller_id>/action/', dashboard_views.admin_seller_action, name='admin_seller_action'),
    path('admin-dashboard/customers/', dashboard_views.admin_customers_list, name='admin_customers_list'),

    path('customer-dashboard/', customer_views.customer_dashboard, name='customer_dashboard'),

    path('seller-dashboard/', seller_views.seller_dashboard, name='seller_dashboard'),
    path('seller-dashboard/products/', seller_views.seller_products, name='seller_products'),
    path('seller-dashboard/products/add/', seller_views.seller_product_add, name='seller_product_add'),
    path('seller-dashboard/products/<int:product_id>/edit/', seller_views.seller_product_edit, name='seller_product_edit'),
    path('seller-dashboard/products/<int:product_id>/toggle-active/', seller_views.seller_product_toggle_active, name='seller_product_toggle_active'),
    path('seller-dashboard/products/<int:product_id>/delete/', seller_views.seller_product_delete, name='seller_product_delete'),
    path('seller-dashboard/products/<int:product_id>/images/', seller_views.seller_product_images, name='seller_product_images'),
    path('seller-dashboard/products/<int:product_id>/images/<int:image_id>/delete/', seller_views.seller_product_image_delete, name='seller_product_image_delete'),
    path('seller-dashboard/orders/', seller_views.seller_orders, name='seller_orders'),
    path('seller-dashboard/orders/<str:order_number>/status/', seller_views.seller_order_update_status, name='seller_order_update_status'),
    path('seller-dashboard/earnings/', seller_views.seller_earnings, name='seller_earnings'),
    path('seller-dashboard/reviews/', seller_views.seller_reviews, name='seller_reviews'),
    path('seller-dashboard/profile/', seller_views.seller_profile_view, name='seller_profile'),

    # Dedicated Staff Admin Dashboard (legacy alias preserved)
    path('dashboard/', dashboard_views.admin_dashboard, name='admin_dashboard'),
    path('dashboard/products/add/', dashboard_views.admin_product_add, name='admin_product_add'),
    path('dashboard/products/<int:product_id>/edit/', dashboard_views.admin_product_edit, name='admin_product_edit'),
    path('dashboard/products/<int:product_id>/delete/', dashboard_views.admin_product_delete, name='admin_product_delete'),
    path('dashboard/orders/<int:order_id>/update/', dashboard_views.admin_order_update, name='admin_order_update'),
    path('dashboard/returns/<int:return_id>/update/', dashboard_views.admin_return_update, name='admin_return_update'),
    path('dashboard/coupons/create/', dashboard_views.admin_coupon_create, name='admin_coupon_create'),
    path('dashboard/offers/create/', dashboard_views.admin_offer_create, name='admin_offer_create'),
    path('dashboard/categories/create/', dashboard_views.admin_category_create, name='admin_category_create'),
    path('dashboard/brands/create/', dashboard_views.admin_brand_create, name='admin_brand_create'),
    path('dashboard/reviews/<int:review_id>/toggle/', dashboard_views.admin_review_toggle, name='admin_review_toggle'),
]
