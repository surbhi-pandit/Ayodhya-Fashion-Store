from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from .models import (
    Address,
    Brand,
    Category,
    Coupon,
    CustomerProfile,
    LimitedOffer,
    NewsletterSubscriber,
    Order,
    Product,
    ReturnRequest,
    Review,
    Seller,
)
from .validators import (
    clean_address_type,
    compose_address_line,
    normalize_indian_phone,
    normalize_indian_pincode,
)


class CheckoutForm(forms.ModelForm):
    """Shipping, delivery option, and payment gateway details collected at checkout."""

    delivery_option = forms.ChoiceField(
        required=False,
        choices=Order.DELIVERY_CHOICES,
        initial=Order.DELIVERY_STANDARD,
        widget=forms.RadioSelect,
    )
    payment_method = forms.ChoiceField(
        choices=Order.PAYMENT_METHOD_CHOICES,
        initial=Order.PAYMENT_UPI,
        widget=forms.RadioSelect,
    )
    save_address = forms.BooleanField(required=False, initial=True)
    selected_address_id = forms.IntegerField(required=False, widget=forms.HiddenInput())
    delivery_landmark = forms.CharField(required=False, max_length=120, widget=forms.HiddenInput())
    delivery_area = forms.CharField(required=False, max_length=140, widget=forms.HiddenInput())
    delivery_state = forms.CharField(required=False, max_length=80, widget=forms.HiddenInput())
    upi_id = forms.CharField(
        required=False,
        max_length=100,
        widget=forms.TextInput(attrs={'placeholder': 'yourname@okaxis'}),
    )
    netbanking_bank = forms.ChoiceField(
        required=False,
        choices=[
            ('', 'Select Bank'),
            ('State Bank of India', 'State Bank of India (SBI)'),
            ('HDFC Bank', 'HDFC Bank'),
            ('ICICI Bank', 'ICICI Bank'),
            ('Axis Bank', 'Axis Bank'),
            ('Kotak Mahindra Bank', 'Kotak Mahindra Bank'),
        ],
    )
    card_holder = forms.CharField(
        required=False,
        max_length=120,
        widget=forms.TextInput(attrs={'placeholder': 'Name on card'}),
    )
    card_number = forms.CharField(
        required=False,
        max_length=24,
        widget=forms.TextInput(attrs={'placeholder': '4532 •••• •••• 4242', 'inputmode': 'numeric'}),
    )
    card_expiry = forms.CharField(
        required=False,
        max_length=7,
        widget=forms.TextInput(attrs={'placeholder': 'MM/YY'}),
    )
    card_cvv = forms.CharField(
        required=False,
        max_length=4,
        widget=forms.PasswordInput(attrs={'placeholder': 'CVV', 'inputmode': 'numeric'}),
    )

    class Meta:
        model = Order
        fields = [
            'full_name',
            'email',
            'phone',
            'address_line',
            'city',
            'postal_code',
            'country',
            'notes',
            'delivery_option',
            'payment_method',
        ]
        widgets = {
            'full_name': forms.TextInput(attrs={'placeholder': 'Amol Vishwakarma'}),
            'email': forms.EmailInput(attrs={'placeholder': 'you@example.com'}),
            'phone': forms.TextInput(attrs={'placeholder': '+91 98200 12345'}),
            'address_line': forms.TextInput(attrs={'placeholder': '14 Kala Ghoda, Fort'}),
            'city': forms.TextInput(attrs={'placeholder': 'Mumbai'}),
            'postal_code': forms.TextInput(attrs={'placeholder': '400001'}),
            'country': forms.TextInput(attrs={'placeholder': 'India'}),
            'notes': forms.Textarea(
                attrs={'rows': 2, 'placeholder': 'Optional delivery instructions or gift note...'}
            ),
        }

    def clean(self):
        cleaned = super().clean()
        method = cleaned.get('payment_method')

        if method == Order.PAYMENT_CARD:
            raw_number = ''.join(ch for ch in (cleaned.get('card_number') or '') if ch.isdigit())
            expiry = (cleaned.get('card_expiry') or '').strip()
            cvv = ''.join(ch for ch in (cleaned.get('card_cvv') or '') if ch.isdigit())
            holder = (cleaned.get('card_holder') or '').strip()

            if not holder:
                self.add_error('card_holder', 'Enter the cardholder name.')
            if len(raw_number) < 13 or len(raw_number) > 19:
                self.add_error('card_number', 'Enter a valid 13-19 digit card number.')
            if len(expiry) != 5 or '/' not in expiry:
                self.add_error('card_expiry', 'Enter expiry in MM/YY format.')
            else:
                mm, yy = expiry.split('/', 1)
                if not (mm.isdigit() and yy.isdigit() and 1 <= int(mm) <= 12):
                    self.add_error('card_expiry', 'Enter a valid expiry month (01-12).')
            if len(cvv) not in (3, 4):
                self.add_error('card_cvv', 'Enter a valid 3 or 4 digit CVV.')

            cleaned['card_last4'] = raw_number[-4:] if len(raw_number) >= 4 else ''
            if raw_number.startswith('4'):
                cleaned['card_brand'] = 'Visa'
            elif raw_number.startswith(('51', '52', '53', '54', '55', '2')):
                cleaned['card_brand'] = 'Mastercard'
            elif raw_number.startswith(('6', '8')):
                cleaned['card_brand'] = 'RuPay'
            else:
                cleaned['card_brand'] = 'Card'

        elif method == Order.PAYMENT_UPI:
            vpa = (cleaned.get('upi_id') or '').strip()
            if vpa and '@' not in vpa:
                self.add_error('upi_id', 'Enter a valid UPI ID (for example: name@okaxis) or leave blank to scan QR.')

        elif method == Order.PAYMENT_NETBANKING:
            if not cleaned.get('netbanking_bank'):
                self.add_error('netbanking_bank', 'Please choose your bank for Net Banking.')

        if not cleaned.get('delivery_option'):
            cleaned['delivery_option'] = Order.DELIVERY_STANDARD

        raw_pin = (cleaned.get('postal_code') or '').strip()
        if raw_pin:
            try:
                cleaned['postal_code'] = normalize_indian_pincode(raw_pin)
            except ValidationError as exc:
                self.add_error('postal_code', exc.message)

        return cleaned


class AddressForm(forms.ModelForm):
    """Add or edit a saved Indian delivery address with manual PIN code entry."""

    address_line = forms.CharField(
        required=False,
        max_length=220,
        label='Full Address Line (Optional if House & Street filled)',
        widget=forms.TextInput(attrs={'placeholder': 'Flat / House No., Street, Area'}),
    )

    class Meta:
        model = Address
        fields = [
            'label',
            'full_name',
            'phone',
            'house_number',
            'street_address',
            'address_line',
            'landmark',
            'area',
            'city',
            'state',
            'postal_code',
            'country',
            'is_default',
        ]
        labels = {
            'label': 'Address Type',
            'phone': 'Mobile Number',
            'house_number': 'House / Flat / Building No.',
            'street_address': 'Street / Road Name',
            'landmark': 'Landmark (Optional)',
            'area': 'Area / Locality',
            'postal_code': 'PIN Code (6-digit)',
        }
        widgets = {
            'full_name': forms.TextInput(attrs={'placeholder': 'Full recipient name'}),
            'phone': forms.TextInput(attrs={'placeholder': '+91 98200 12345'}),
            'house_number': forms.TextInput(attrs={'placeholder': 'House / Flat / Building No.'}),
            'street_address': forms.TextInput(attrs={'placeholder': 'Street / Road Name'}),
            'landmark': forms.TextInput(attrs={'placeholder': 'Near Metro / Landmark (optional)'}),
            'area': forms.TextInput(attrs={'placeholder': 'Area / Locality'}),
            'city': forms.TextInput(attrs={'placeholder': 'Mumbai'}),
            'state': forms.TextInput(attrs={'placeholder': 'Maharashtra'}),
            'postal_code': forms.TextInput(attrs={
                'placeholder': '400001',
                'maxlength': '6',
                'inputmode': 'numeric',
                'pattern': '[1-9][0-9]{5}',
            }),
        }

    def clean_label(self):
        return clean_address_type(self.cleaned_data.get('label'))

    def clean_phone(self):
        return normalize_indian_phone(self.cleaned_data.get('phone'))

    def clean_postal_code(self):
        return normalize_indian_pincode(self.cleaned_data.get('postal_code'))

    def clean(self):
        cleaned = super().clean()
        house = (cleaned.get('house_number') or '').strip()
        street = (cleaned.get('street_address') or '').strip()
        area = (cleaned.get('area') or '').strip()
        line = (cleaned.get('address_line') or '').strip()

        composed = compose_address_line(house, street, area, fallback=line)
        if not composed:
            self.add_error('address_line', 'Enter your house/flat, street address, or full address line.')
        else:
            cleaned['address_line'] = composed

        return cleaned


class ReturnRequestForm(forms.ModelForm):
    """Customer order return or replacement request."""

    class Meta:
        model = ReturnRequest
        fields = ['request_type', 'reason']
        widgets = {
            'reason': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Describe the issue or reason for return/replacement...'}),
        }


class ReviewForm(forms.ModelForm):
    """Customer product review form."""

    class Meta:
        model = Review
        fields = ['author_name', 'rating', 'comment']
        widgets = {
            'author_name': forms.TextInput(attrs={'placeholder': 'Your name'}),
            'rating': forms.Select(
                choices=[
                    (5, '5 — Exceptional'),
                    (4, '4 — Very Good'),
                    (3, '3 — Solid'),
                    (2, '2 — Fair'),
                    (1, '1 — Needs Work'),
                ]
            ),
            'comment': forms.Textarea(
                attrs={'rows': 3, 'placeholder': 'Share your honest experience with this product...'}
            ),
        }


class NewsletterForm(forms.ModelForm):
    """Footer newsletter signup form."""

    class Meta:
        model = NewsletterSubscriber
        fields = ['email']
        widgets = {
            'email': forms.EmailInput(attrs={'placeholder': 'Enter your email'}),
        }


class OrderLookupForm(forms.Form):
    """Lookup form allowing guests to track an order by number and email."""

    order_number = forms.CharField(
        max_length=24,
        widget=forms.TextInput(attrs={'placeholder': 'e.g. AF-A1B2C3D4'}),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={'placeholder': 'Order confirmation email'}),
    )


class StoreRegisterForm(UserCreationForm):
    """Clean storefront customer registration form (always assigns CUSTOMER role)."""

    email = forms.EmailField(required=True)
    first_name = forms.CharField(max_length=60, required=True)
    last_name = forms.CharField(max_length=60, required=False)

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'password1', 'password2']


class SellerRegisterForm(UserCreationForm):
    """Public seller registration form creating a SELLER account with PENDING approval."""

    full_name = forms.CharField(
        max_length=120,
        required=True,
        widget=forms.TextInput(attrs={'placeholder': 'Full legal name'}),
    )
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={'placeholder': 'business@yourstore.in'}),
    )
    phone = forms.CharField(
        max_length=32,
        required=True,
        widget=forms.TextInput(attrs={'placeholder': '+91 98200 12345'}),
    )
    store_name = forms.CharField(
        max_length=120,
        required=True,
        widget=forms.TextInput(attrs={'placeholder': 'e.g. Sharma Electronics Hub'}),
    )
    store_description = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'rows': 3, 'placeholder': 'Briefly describe what your store sells...'}),
    )
    business_address = forms.CharField(
        required=True,
        widget=forms.Textarea(attrs={'rows': 2, 'placeholder': 'Full registered business address'}),
    )
    gst_number = forms.CharField(
        max_length=32,
        required=False,
        label='GST Number (optional)',
        widget=forms.TextInput(attrs={'placeholder': 'e.g. 27AABCU9603R1ZM'}),
    )
    pan_number = forms.CharField(
        max_length=24,
        required=False,
        label='PAN Number (optional)',
        widget=forms.TextInput(attrs={'placeholder': 'e.g. ABCDE1234F'}),
    )

    class Meta:
        model = User
        fields = ['username', 'full_name', 'email', 'phone', 'store_name', 'store_description', 'business_address', 'gst_number', 'pan_number', 'password1', 'password2']

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email address already exists.')
        return email


class SellerProfileForm(forms.ModelForm):
    """Seller self-service store profile editor (cannot edit role or approval_status)."""

    class Meta:
        model = Seller
        fields = ['full_name', 'phone', 'store_name', 'store_description', 'business_address', 'gst_number', 'pan_number']
        widgets = {
            'store_description': forms.Textarea(attrs={'rows': 3}),
            'business_address': forms.Textarea(attrs={'rows': 2}),
        }


class SellerProductForm(forms.ModelForm):
    """Seller-scoped product form (seller owner is assigned strictly server-side)."""

    class Meta:
        model = Product
        fields = [
            'category',
            'brand',
            'sub_category',
            'name',
            'slug',
            'sku',
            'subtitle',
            'description',
            'materials',
            'dimensions',
            'warranty_info',
            'return_policy',
            'price',
            'compare_at_price',
            'image_path',
            'stock',
            'is_active',
        ]
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
            'image_path': forms.TextInput(attrs={'placeholder': 'store/images/product-phone.jpg (optional if uploading below)'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['image_path'].required = False
        self.fields['slug'].required = False


class CustomerProfileForm(forms.ModelForm):
    """Customer profile and avatar settings."""

    first_name = forms.CharField(max_length=60, required=True)
    last_name = forms.CharField(max_length=60, required=False)
    email = forms.EmailField(required=True)

    class Meta:
        model = CustomerProfile
        fields = ['avatar_choice', 'phone', 'city']
        widgets = {
            'phone': forms.TextInput(attrs={'placeholder': '+91 98200 12345'}),
            'city': forms.TextInput(attrs={'placeholder': 'Mumbai'}),
        }


class AdminProductForm(forms.ModelForm):
    """Admin dashboard product creation & editing form."""

    class Meta:
        model = Product
        fields = [
            'category',
            'brand',
            'seller',
            'sub_category',
            'name',
            'slug',
            'sku',
            'subtitle',
            'description',
            'materials',
            'dimensions',
            'warranty_info',
            'return_policy',
            'price',
            'compare_at_price',
            'image_path',
            'badge',
            'stock',
            'is_trending',
            'is_bestseller',
            'is_featured',
            'is_limited_offer',
            'is_active',
        ]


class AdminCouponForm(forms.ModelForm):
    """Admin dashboard coupon form."""

    class Meta:
        model = Coupon
        fields = ['code', 'description', 'discount_type', 'discount_value', 'min_order_amount', 'max_discount', 'is_active']


class AdminOfferForm(forms.ModelForm):
    """Admin dashboard promotional limited offer form."""

    class Meta:
        model = LimitedOffer
        fields = ['title', 'subtitle', 'badge_text', 'promo_code', 'discount_percent', 'ends_at', 'is_active']
        widgets = {
            'ends_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }


class AdminCategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ['name', 'slug', 'tagline', 'description', 'sort_order']


class AdminBrandForm(forms.ModelForm):
    class Meta:
        model = Brand
        fields = ['name', 'slug', 'tagline', 'is_featured']
