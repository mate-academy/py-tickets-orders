import datetime

from unittest.mock import patch

from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from cinema.models import (
    Actor,
    CinemaHall,
    Genre,
    Movie,
    MovieSession,
    Order,
    Ticket,
)
from cinema.serializers import OrderSerializer
from user.models import User

ORDERS_URL = "/api/cinema/orders/"
SESSIONS_URL = "/api/cinema/movie_sessions/"
MOVIES_URL = "/api/cinema/movies/"


class OrderTests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.user = User.objects.create_user(username="bob", password="x")
        self.other_user = User.objects.create_user(
            username="eve", password="x"
        )
        self.movie = Movie.objects.create(
            title="Up", description="House", duration=96
        )
        self.hall = CinemaHall.objects.create(
            name="Green", rows=5, seats_in_row=6
        )
        self.session = MovieSession.objects.create(
            show_time=timezone.make_aware(
                datetime.datetime(2026, 1, 2, 18)
            ),
            movie=self.movie,
            cinema_hall=self.hall,
        )
        self.client.force_authenticate(self.user)

    def order_payload(self, *places: tuple[int, int]) -> dict:
        return {
            "tickets": [
                {"row": row, "seat": seat, "movie_session": self.session.id}
                for row, seat in places
            ]
        }

    def create_order(self, user: User, row: int, seat: int) -> Order:
        order = Order.objects.create(user=user)
        Ticket.objects.create(
            order=order, movie_session=self.session, row=row, seat=seat
        )
        return order

    def test_orders_need_login(self) -> None:
        self.client.force_authenticate(None)

        listed = self.client.get(ORDERS_URL)
        created = self.client.post(
            ORDERS_URL, self.order_payload((1, 1)), format="json"
        )

        self.assertEqual(listed.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(created.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(Order.objects.count(), 0)

    def test_user_sees_only_own_orders(self) -> None:
        own_order = self.create_order(self.user, 1, 1)
        self.create_order(self.other_user, 1, 2)

        response = self.client.get(ORDERS_URL)

        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], own_order.id)

    def test_create_order_for_logged_in_user(self) -> None:
        response = self.client.post(
            ORDERS_URL,
            {
                **self.order_payload((2, 1), (2, 2)),
                "user": self.other_user.id,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        order = Order.objects.get(id=response.data["id"])
        self.assertEqual(order.user, self.user)
        self.assertEqual(
            sorted(order.tickets.values_list("row", "seat")),
            [(2, 1), (2, 2)],
        )

    def test_orders_are_paginated(self) -> None:
        for seat in range(1, 7):
            self.create_order(self.user, 1, seat)
        for seat in range(1, 7):
            self.create_order(self.user, 2, seat)

        first_page = self.client.get(ORDERS_URL)
        second_page = self.client.get(f"{ORDERS_URL}?page=2")

        self.assertEqual(first_page.data["count"], 12)
        self.assertEqual(len(first_page.data["results"]), 10)
        self.assertIsNotNone(first_page.data["next"])
        self.assertEqual(len(second_page.data["results"]), 2)

    def test_wrong_tickets_are_rejected(self) -> None:
        self.create_order(self.other_user, 1, 1)
        wrong_payloads = {
            "row out of hall": self.order_payload((6, 1)),
            "seat out of hall": self.order_payload((1, 7)),
            "row zero": self.order_payload((0, 1)),
            "taken place": self.order_payload((1, 1)),
            "same place twice": self.order_payload((3, 3), (3, 3)),
            "no tickets": {"tickets": []},
        }
        for name, payload in wrong_payloads.items():
            with self.subTest(name):
                response = self.client.post(
                    ORDERS_URL, payload, format="json"
                )
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST
                )

        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(Ticket.objects.count(), 1)

    def test_order_is_not_saved_when_a_ticket_fails(self) -> None:
        create_ticket = Ticket.objects.create
        created_tickets = []

        def create_then_fail(**ticket_data: object) -> Ticket:
            if created_tickets:
                raise IntegrityError("Place was taken at the same moment.")
            created_tickets.append(create_ticket(**ticket_data))
            return created_tickets[-1]

        serializer = OrderSerializer(data=self.order_payload((1, 1), (1, 2)))
        serializer.is_valid(raise_exception=True)
        with patch.object(
            Ticket.objects, "create", side_effect=create_then_fail
        ):
            with self.assertRaises(IntegrityError):
                serializer.save(user=self.user)

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(Ticket.objects.count(), 0)

    def test_order_list_shows_session_details(self) -> None:
        self.create_order(self.user, 4, 5)

        ticket = self.client.get(ORDERS_URL).data["results"][0]["tickets"][0]

        self.assertEqual(
            ticket["movie_session"],
            {
                "id": self.session.id,
                "show_time": "2026-01-02T18:00:00Z",
                "movie_title": "Up",
                "cinema_hall_name": "Green",
                "cinema_hall_capacity": 30,
            },
        )

    def test_taken_places_and_tickets_available(self) -> None:
        other_session = MovieSession.objects.create(
            show_time=self.session.show_time,
            movie=self.movie,
            cinema_hall=self.hall,
        )
        self.create_order(self.user, 1, 1)
        self.create_order(self.other_user, 5, 6)

        detail = self.client.get(f"{SESSIONS_URL}{self.session.id}/")
        sessions = {
            session["id"]: session["tickets_available"]
            for session in self.client.get(SESSIONS_URL).data
        }

        self.assertEqual(
            detail.data["taken_places"],
            [{"row": 1, "seat": 1}, {"row": 5, "seat": 6}],
        )
        self.assertEqual(
            sessions, {self.session.id: 28, other_session.id: 30}
        )

    def test_number_of_queries_does_not_grow(self) -> None:
        for seat in range(1, 6):
            self.create_order(self.user, 1, seat)
            MovieSession.objects.create(
                show_time=self.session.show_time,
                movie=self.movie,
                cinema_hall=self.hall,
            )

        with self.assertNumQueries(6):
            self.client.get(ORDERS_URL)
        with self.assertNumQueries(1):
            self.client.get(SESSIONS_URL)


class FilterTests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.drama = Genre.objects.create(name="Drama")
        self.crime = Genre.objects.create(name="Crime")
        self.movie = Movie.objects.create(
            title="The Godfather", description="Family", duration=175
        )
        self.movie.genres.add(self.drama, self.crime)

    def test_movie_in_two_genres_is_returned_once(self) -> None:
        response = self.client.get(
            f"{MOVIES_URL}?genres={self.drama.id},{self.crime.id}"
        )

        self.assertEqual(len(response.data), 1)

    def test_title_filter_ignores_letter_case(self) -> None:
        response = self.client.get(f"{MOVIES_URL}?title=GODFATHER")

        self.assertEqual(len(response.data), 1)

    def test_wrong_filter_values_return_400(self) -> None:
        urls = (
            f"{MOVIES_URL}?genres=drama",
            f"{MOVIES_URL}?actors=1,a",
            f"{SESSIONS_URL}?movie=abc",
            f"{SESSIONS_URL}?date=yesterday",
            f"{SESSIONS_URL}?date=2026-13-45",
        )
        for url in urls:
            with self.subTest(url):
                response = self.client.get(url)
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST
                )
