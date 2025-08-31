from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth import authenticate, login, logout
from django.contrib import messages
from .models import Product, Order
from django.conf import settings
from django.contrib.auth.models import User
import stripe
import json
from django.http import JsonResponse, HttpResponse, HttpResponseNotFound
from django.urls import reverse
from django.db import transaction
from .forms import ProductForm

stripe.api_key = settings.STRIPE_SECRET_KEY

def index(request):
    products = Product.objects.all()
    return render(request, 'myapp/index.html', {'products': products})

def product_detail(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    product_image = product.image.url if product.image else '/static/myapp/default_product_image.png'
    stripe_publishable_key = settings.STRIPE_PUBLISHABLE_KEY
    return render(request, 'myapp/product_detail.html', {
        'product': product,
        'product_image': product_image,
        'stripe_publishable_key': stripe_publishable_key
    })

def create_checkout_session(request, product_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Invalid HTTP method'}, status=405)

    try:
        request_data = json.loads(request.body)
        email = request_data.get('email')
        if not email:
            return JsonResponse({'error': 'Email is required'}, status=400)

        product = get_object_or_404(Product, id=product_id)

        checkout_session = stripe.checkout.Session.create(
            customer_email=email,
            payment_method_types=['card'],
            line_items=[{
                'price_data': {
                    'currency': 'usd',
                    'product_data': {'name': product.name},
                    'unit_amount': int(product.price * 100),
                },
                'quantity': 1,
            }],
            mode='payment',
            success_url=request.build_absolute_uri(reverse('success')) + '?session_id={CHECKOUT_SESSION_ID}',
            cancel_url=request.build_absolute_uri(reverse('failed')),
        )

        with transaction.atomic():
            order = Order.objects.create(
                customer_email=email,
                product=product,
                stripe_session_id=checkout_session.id,  # ← important fix here
                stripe_payment_intent=checkout_session.payment_intent,
                amount=product.price,
                # Optionally associate user if logged in:
                # user=request.user if request.user.is_authenticated else None,
            )

        return JsonResponse({'id': checkout_session.id})

    except stripe.error.StripeError as e:
        return JsonResponse({'error': str(e)}, status=500)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)

def payment_success(request):
    session_id = request.GET.get('session_id')
    if not session_id:
        return HttpResponseNotFound(render(request, 'myapp/failed.html'))

    try:
        session = stripe.checkout.Session.retrieve(session_id)
        order = get_object_or_404(Order, stripe_session_id=session.id)

        order.stripe_payment_intent = session.payment_intent
        order.has_paid = True
        order.save()
        product = get_object_or_404(Product, id=order.product.id)
        return render(request, 'myapp/success.html', {'order': order, 'product': product})
    except stripe.error.StripeError:
        return HttpResponse("Error retrieving payment session", status=500)

def payment_failed(request):
    return render(request, 'myapp/failed.html')

def add_product(request):
    if request.method == 'POST':
        form = ProductForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            return render(request, 'myapp/product_added.html')
    else:
        form = ProductForm()
    return render(request, 'myapp/add_product.html', {'form': form})

def edit_product(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    if request.method == 'POST':
        form = ProductForm(request.POST, request.FILES, instance=product)
        if form.is_valid():
            form.save()
            return render(request, 'myapp/product_edited.html', {'product': product})
    else:
        form = ProductForm(instance=product)
    return render(request, 'myapp/edit_product.html', {'form': form, 'product': product})

def delete_product(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    if request.method == 'POST':
        product.delete()
        return render(request, 'myapp/product_deleted.html')
    return render(request, 'myapp/confirm_delete.html', {'product': product})

def dashboard(request):
    products = Product.objects.all()
    if not products:
        message = "No products available. Please add products."
        return render(request, 'myapp/dashboard.html', {'message': message})
    return render(request, 'myapp/dashboard.html', {'products': products})

def orders(request):
    orders = Order.objects.all().order_by('-created_at')
    return render(request, 'myapp/orders.html', {'orders': orders})

def sales(request):
    orders = Order.objects.filter(has_paid=True)
    total_sales = sum(order.amount for order in orders)
    return render(request, 'myapp/sales.html', {'orders': orders, 'total_sales': total_sales})

def purchase_history(request):
    if not request.user.is_authenticated:
        return render(request, 'myapp/unauthorized.html')
    orders = Order.objects.filter(user=request.user).order_by('-created_at')
    return render(request, 'myapp/purchases.html', {'orders': orders})

def user_login(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            return redirect('index')
        else:
            messages.error(request, 'Invalid username or password')
    return render(request, 'myapp/login.html')

def user_logout(request):
    user = request.user
    if user.is_authenticated:
        logout(request)
    return redirect('index')

def register(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        email = request.POST.get('email')
        password = request.POST.get('password')
        if User.objects.filter(username=username).exists():
            messages.error(request, 'Username already exists')
        elif User.objects.filter(email=email).exists():
            messages.error(request, 'Email already registered')
        else:
            User.objects.create_user(username=username, email=email, password=password)
            messages.success(request, 'Registration successful. Please log in.')
            return redirect('login')
    return render(request, 'myapp/register.html')