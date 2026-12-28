import 'react-native-gesture-handler';
import React from 'react';
import { NavigationContainer } from '@react-navigation/native';
import { createStackNavigator } from '@react-navigation/stack';
import { StatusBar } from 'expo-status-bar';
import HomeScreen from './src/screens/HomeScreen';
import RecipeResultScreen from './src/screens/RecipeResultScreen';
import { RecipeResponse } from './src/types';

type RootStackParamList = {
  Home: undefined;
  RecipeResult: { result: RecipeResponse };
};

const Stack = createStackNavigator<RootStackParamList>();

export default function App() {
  return (
    <NavigationContainer>
      <StatusBar style="light" />
      <Stack.Navigator
        screenOptions={{
          headerStyle: {
            backgroundColor: '#1a1a2e',
          },
          headerTintColor: '#fff',
          headerTitleStyle: {
            fontWeight: 'bold',
          },
        }}
      >
        <Stack.Screen 
          name="Home" 
          component={HomeScreen}
          options={{ 
            title: 'AdaptiveEats',
            headerShown: false 
          }} 
        />
        <Stack.Screen 
          name="RecipeResult" 
          component={RecipeResultScreen}
          options={{ 
            title: 'Recipe Adapted',
            headerBackTitle: 'Back'
          }} 
        />
      </Stack.Navigator>
    </NavigationContainer>
  );
}