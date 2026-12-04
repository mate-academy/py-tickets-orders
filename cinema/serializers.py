from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers

from cinema.models import (
    Genre,
    Actor,
    CinemaHall,
    Movie,
    MovieSession,
    Order,
    Ticket,
)


class GenreSerializer(serializers.ModelSerializer):
    class Meta:
        model = Genre
        fields = ("id", "name")


class ActorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Actor
        fields = ("id", "first_name", "last_name", "full_name")


class CinemaHallSerializer(serializers.ModelSerializer):
    class Meta:
        model = CinemaHall
        fields = ("id", "name", "rows", "seats_in_row", "capacity")


class MovieSerializer(serializers.ModelSerializer):
    class Meta:
        model = Movie
        fields = ("id", "title", "description", "duration", "genres", "actors")


class MovieListSerializer(MovieSerializer):
    genres = serializers.SlugRelatedField(
        many=True, read_only=True, slug_field="name"
    )
    actors = serializers.SlugRelatedField(
        many=True, read_only=True, slug_field="full_name"
    )


class MovieDetailSerializer(MovieSerializer):
    genres = GenreSerializer(many=True, read_only=True)
    actors = ActorSerializer(many=True, read_only=True)

    class Meta:
        model = Movie
        fields = ("id", "title", "description", "duration", "genres", "actors")


class MovieSessionSerializer(serializers.ModelSerializer):
    class Meta:
        model = MovieSession
        fields = ("id", "show_time", "movie", "cinema_hall")


class MovieSessionListSerializer(MovieSessionSerializer):
    movie_title = serializers.CharField(source="movie.title", read_only=True)
    cinema_hall_name = serializers.CharField(
        source="cinema_hall.name", read_only=True
    )
    cinema_hall_capacity = serializers.IntegerField(
        source="cinema_hall.capacity", read_only=True
    )
    tickets_available = serializers.SerializerMethodField()

    def get_tickets_available(self, obj):
        return obj.cinema_hall.capacity - obj.tickets.count()

    class Meta:
        model = MovieSession
        fields = (
            "id",
            "show_time",
            "movie_title",
            "cinema_hall_name",
            "cinema_hall_capacity",
            "tickets_available",
        )


class TakenPlaceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ticket
        fields = ("row", "seat")


class MovieSessionDetailSerializer(MovieSessionSerializer):
    movie = MovieListSerializer(read_only=True)
    cinema_hall = CinemaHallSerializer(read_only=True)
    taken_places = TakenPlaceSerializer(
        source="tickets", many=True, read_only=True
    )

    class Meta:
        model = MovieSession
        fields = ("id", "show_time", "movie", "cinema_hall", "taken_places")


class TicketReadSerializer(serializers.ModelSerializer):
    movie_session = serializers.SerializerMethodField()

    def get_movie_session(self, ticket):
        session = ticket.movie_session
        return {
            "id": session.id,
            "show_time": session.show_time,
            "movie_title": session.movie.title,
            "cinema_hall_name": session.cinema_hall.name,
            "cinema_hall_capacity": session.cinema_hall.capacity,
        }

    class Meta:
        model = Ticket
        fields = ("id", "row", "seat", "movie_session")


class TicketCreateSerializer(serializers.ModelSerializer):
    movie_session = serializers.PrimaryKeyRelatedField(
        queryset=MovieSession.objects.all()
    )

    class Meta:
        model = Ticket
        fields = ("row", "seat", "movie_session")

    def validate(self, attrs):
        session = attrs["movie_session"]
        hall = session.cinema_hall
        row, seat = attrs["row"], attrs["seat"]
        if not 1 <= row <= hall.rows:
            raise serializers.ValidationError(
                {"row": f"Must be between 1 and {hall.rows}."}
            )
        if not 1 <= seat <= hall.seats_in_row:
            raise serializers.ValidationError(
                {"seat": f"Must be between 1 and {hall.seats_in_row}."}
            )
        if Ticket.objects.filter(
            movie_session=session, row=row, seat=seat
        ).exists():
            raise serializers.ValidationError(
                "This seat is already taken for the selected session."
            )
        return attrs


class OrderReadSerializer(serializers.ModelSerializer):
    tickets = TicketReadSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = ("id", "tickets", "created_at")


class OrderCreateSerializer(serializers.ModelSerializer):
    tickets = TicketCreateSerializer(many=True)

    class Meta:
        model = Order
        fields = ("tickets",)

    def validate_tickets(self, tickets):
        seats = set()
        for ticket in tickets:
            key = (ticket["movie_session"].id, ticket["row"], ticket["seat"])
            if key in seats:
                raise serializers.ValidationError(
                    "Duplicate seats are not allowed in one order."
                )
            seats.add(key)
        return tickets

    def create(self, validated_data):
        tickets_data = validated_data.pop("tickets")
        try:
            with transaction.atomic():
                order = Order.objects.create(user=self.context["request"].user)
                for ticket_data in tickets_data:
                    Ticket.objects.create(order=order, **ticket_data)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        except IntegrityError as exc:
            raise serializers.ValidationError(
                "A requested seat is no longer available."
            ) from exc
        return order
